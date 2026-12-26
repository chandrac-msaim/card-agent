"""Kafka producer: send made-up card payments.

uv run make_payment.py normal     a usual purchase
uv run make_payment.py unusual    a large purchase at a new shop
uv run make_payment.py fraud      Singapore, then Lagos minutes later
"""
import json
import sys
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from confluent_kafka import Producer

from fraud_checker import TOPIC

# amount, merchant, country, channel, minutes ago
SCENARIOS = {
    "normal": [(58.90, "FreshMart", "SG", "in_store", 0)],
    "unusual": [(480.00, "GadgetWorld", "SG", "online", 0)],
    "fraud": [(6.80, "City Coffee", "SG", "in_store", 30),
              (2400.00, "Lagos Electronics", "NG", "in_store", 2),
              (2400.00, "Lagos Electronics", "NG", "in_store", 1)],
}


def main(name: str, servers: str = "localhost:9092"):
    producer = Producer({"bootstrap.servers": servers, "broker.address.family": "v4",
                         "enable.idempotence": True, "message.timeout.ms": 10000})

    def on_delivery(error, message):
        print(f"FAILED {error}" if error else f"sent {json.loads(message.value())['payment_id']}")

    for amount, merchant, country, channel, ago in SCENARIOS[name]:
        payment = {
            "payment_id": f"TX-{uuid4().hex[:6].upper()}",
            "card_ref": "c_8f21",     # the bank's own ID, never the card number
            "amount": amount, "currency": "SGD", "merchant": merchant,
            "country": country, "channel": channel,
            "time": (datetime.now(timezone.utc) - timedelta(minutes=ago)).isoformat(),
        }
        # key = card, so one card's payments stay in order
        producer.produce(TOPIC, key=payment["card_ref"], value=json.dumps(payment),
                         on_delivery=on_delivery)
    producer.flush()


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in SCENARIOS:
        sys.exit(__doc__)
    main(sys.argv[1])
