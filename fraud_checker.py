"""Kafka consumer: score every card payment with rules.py. Leave it running.

uv run fraud_checker.py
"""
import json
import time
from datetime import datetime, timedelta

from confluent_kafka import Consumer, KafkaException, Producer, TopicPartition

import bank
from rules import Transaction, assess

TOPIC = "card.transactions"
DLQ = f"{TOPIC}.dlq"
STATUS = {"approve": "approved", "hold": "held", "block": "blocked"}


class BadMessage(Exception):
    """This message can never work, so retrying won't help."""


def parse(value: bytes | None) -> dict:
    try:
        p = json.loads(value)
        return {**{k: str(p[k]) for k in ("payment_id", "card_ref", "currency", "merchant",
                                          "country", "channel")},
                "amount": float(p["amount"]), "time": datetime.fromisoformat(p["time"])}
    except (TypeError, ValueError, KeyError) as error:
        raise BadMessage(f"{type(error).__name__}: {error}") from error


def build_facts(db, card, p: dict) -> Transaction:
    """Turn raw history into the yes/no facts that the rules need."""
    rows = db.execute("SELECT * FROM payments WHERE card_ref = ? ORDER BY time",
                      (card["card_ref"],)).fetchall()
    earlier = [r for r in rows if datetime.fromisoformat(r["time"]) < p["time"]]
    good = [r for r in earlier if r["status"] == "approved"]

    def within(row, hours):
        return p["time"] - datetime.fromisoformat(row["time"]) <= timedelta(hours=hours)

    return Transaction(
        amount=p["amount"],
        avg_amount=sum(r["amount"] for r in good) / len(good) if good else 0,
        new_merchant=p["merchant"] not in {r["merchant"] for r in good},
        new_country=p["country"] not in {r["country"] for r in good},
        tries_last_hour=1 + sum(within(r, 1) for r in earlier),
        impossible_travel=p["channel"] == "in_store" and any(
            r["channel"] == "in_store" and r["country"] != p["country"] and within(r, 2)
            for r in good),
        travel_notice=bool(card["travel_notice"]),
        card_reported_stolen=card["status"] == "stolen",
    )


def handle(value: bytes | None) -> str:
    """Score one payment and save the result. Safe to repeat."""
    p = parse(value)
    with bank.connect() as db:
        if db.execute("SELECT 1 FROM payments WHERE payment_id = ?", (p["payment_id"],)).fetchone():
            return f"duplicate {p['payment_id']}"
        card = db.execute("SELECT * FROM cards WHERE card_ref = ?", (p["card_ref"],)).fetchone()
        if card is None:
            raise BadMessage(f"unknown card {p['card_ref']}")
        if card["status"] == "blocked":
            result = {"action": "block", "score": 100, "rules_hit": ["card_blocked"]}
        else:
            result = assess(build_facts(db, card, p))
        status = STATUS[result["action"]]
        db.execute("INSERT INTO payments VALUES (?,?,?,?,?,?,?,?,?,?,?)", (
            p["payment_id"], p["card_ref"], p["time"].isoformat(), p["amount"], p["currency"],
            p["merchant"], p["country"], p["channel"], status, result["score"],
            ",".join(result["rules_hit"])))
    return (f"{status:9} {p['payment_id']}  {p['currency']} {p['amount']:>8,.2f}  "
            f"score {result['score']:>3}  {', '.join(result['rules_hit']) or '-'}")


def run(servers: str = "localhost:9092", keep_going=lambda: True, wait: float = 5):
    consumer = Consumer({
        "bootstrap.servers": servers,
        "broker.address.family": "v4",
        "group.id": "fraud-checker",
        "auto.offset.reset": "earliest",
        "enable.auto.commit": False,     # commit only after the result is saved
    })
    dlq = Producer({"bootstrap.servers": servers, "broker.address.family": "v4"})
    consumer.subscribe([TOPIC])
    try:
        while keep_going():
            for payment_id in bank.decline_late_payments():
                print(f"declined  {payment_id}  no reply in {bank.REPLY_MINUTES} minutes", flush=True)
            message = consumer.poll(1.0)
            if message is None:
                continue
            if message.error():
                if message.error().fatal():
                    raise KafkaException(message.error())
                print(f"kafka: {message.error()}")
                continue
            try:
                print(handle(message.value()), flush=True)
            except BadMessage as error:
                print(f"to DLQ    {error}", flush=True)
                dlq.produce(DLQ, key=message.key(), value=message.value(),
                            headers={"error": str(error)})
                if dlq.flush(10):
                    raise RuntimeError("couldn't write to the DLQ") from error
            except Exception as error:
                print(f"retrying  {error}", flush=True)
                time.sleep(wait)
                consumer.seek(TopicPartition(message.topic(), message.partition(), message.offset()))
                continue
            consumer.commit(message, asynchronous=False)
    finally:
        consumer.close()


if __name__ == "__main__":
    print("Checking card payments. Press Ctrl+C to stop.")
    try:
        run()
    except KeyboardInterrupt:
        print("Stopped.")
