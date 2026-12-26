"""Kafka producer: announce that a policy was changed or deleted.

uv run publish_policy.py                     publish every policy
uv run publish_policy.py disputes            publish one
uv run publish_policy.py --delete travel     remove one from the index
"""
import sys

from confluent_kafka import Producer

from rag import POLICIES

TOPIC = "policy.updates"


def on_delivery(error, message):
    name = message.key().decode()
    if error:
        print(f"FAILED   {name}: {error}")
    else:
        print(f"sent     {name}  (offset {message.offset()})")


def main(args: list[str], servers: str = "localhost:9092"):
    producer = Producer({
        "bootstrap.servers": servers,
        "broker.address.family": "v4",  # Docker listens on 127.0.0.1 only
        "enable.idempotence": True,     # retries can't create duplicates or reorder
        "message.timeout.ms": 10000,
    })
    if args[:1] == ["--delete"]:
        events = {doc_id: None for doc_id in args[1:]}   # None = tombstone
    else:
        names = args or sorted(p.stem for p in POLICIES.glob("*.md"))
        events = {n: (POLICIES / f"{n}.md").read_bytes() for n in names}

    for doc_id, value in events.items():
        # key = doc_id, so updates to one document stay in order
        producer.produce(TOPIC, key=doc_id, value=value, on_delivery=on_delivery)
    producer.flush()


if __name__ == "__main__":
    main(sys.argv[1:])
