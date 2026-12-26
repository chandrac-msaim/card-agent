"""Kafka consumer: keep the policy index up to date. Leave it running.

uv run policy_indexer.py
"""
import time

from confluent_kafka import Consumer, KafkaException, Producer, TopicPartition

import rag
from publish_policy import TOPIC

DLQ = f"{TOPIC}.dlq"


class BadMessage(Exception):
    """This message can never work, so retrying won't help."""


def handle(store, key: bytes | None, value: bytes | None) -> str:
    """Apply one event to the index. Safe to repeat."""
    if not key:
        raise BadMessage("no doc_id in the key")
    try:
        doc_id = key.decode()
        text = None if value is None else value.decode().replace("\r\n", "\n")
    except UnicodeDecodeError as error:
        raise BadMessage(f"not UTF-8 text: {error}") from error

    if text is None:
        rag.delete_document(store, doc_id)
        return f"deleted    {doc_id}"
    if not rag.split(doc_id, text):
        raise BadMessage(f"{doc_id} has no '## ' sections")
    return f"{rag.index_document(store, doc_id, text):10} {doc_id}"


def run(store, servers: str = "localhost:9092", keep_going=lambda: True, wait: float = 5):
    consumer = Consumer({
        "bootstrap.servers": servers,
        "broker.address.family": "v4",   # Docker listens on 127.0.0.1 only
        "group.id": "policy-indexer",
        "auto.offset.reset": "earliest",
        "enable.auto.commit": False,     # commit only after the index is updated
    })
    dlq = Producer({"bootstrap.servers": servers, "broker.address.family": "v4"})
    consumer.subscribe([TOPIC])
    try:
        while keep_going():
            message = consumer.poll(1.0)
            if message is None:
                continue
            if message.error():
                if message.error().fatal():
                    raise KafkaException(message.error())
                print(f"kafka: {message.error()}")
                continue
            try:
                print(handle(store, message.key(), message.value()), flush=True)
            except BadMessage as error:
                # Bad data: park it and move on
                print(f"to DLQ     {error}", flush=True)
                dlq.produce(DLQ, key=message.key(), value=message.value(),
                            headers={"error": str(error)})
                if dlq.flush(10):
                    raise RuntimeError("couldn't write to the DLQ") from error
            except Exception as error:
                # Ollama or Chroma is down: go back and try the same message again
                print(f"retrying   {error}", flush=True)
                time.sleep(wait)
                consumer.seek(TopicPartition(message.topic(), message.partition(), message.offset()))
                continue
            consumer.commit(message, asynchronous=False)
    finally:
        consumer.close()


if __name__ == "__main__":
    print("Watching for policy changes. Press Ctrl+C to stop.")
    try:
        run(rag.open_store())
    except KeyboardInterrupt:
        print("Stopped.")
