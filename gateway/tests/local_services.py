"""Kafka and S3 for the integration tests, without containers.

    python tests/local_services.py &

Starts librdkafka's built-in mock broker (the real wire protocol, in memory) and moto's S3
server, creates the topics and the bucket, and writes the addresses as shell exports to
``.local-services.env``. Postgres and Redis are expected to run already. For tests only: the
mock broker keeps nothing and does not handle consumer-group rebalances well.
"""

from __future__ import annotations

import os
import signal
import threading

import boto3
from confluent_kafka import Producer
from moto.server import ThreadedMotoServer

TOPICS = (
    "behavior_events",
    "device_events",
    "login_events",
    "transaction_events",
    "risk_scores",
    "decisions",
)
ENV_FILE = os.environ.get("LOCAL_SERVICES_ENV", ".local-services.env")


def main() -> None:
    broker = Producer({"test.mock.num.brokers": "1", "bootstrap.servers": "ignored"})
    node = next(iter(broker.list_topics(timeout=10).brokers.values()))
    for topic in TOPICS:  # asking for a topic's metadata creates it
        broker.list_topics(topic, timeout=10)

    server = ThreadedMotoServer(ip_address="127.0.0.1", port=0)
    server.start()
    _, port = server.get_host_and_port()
    endpoint = f"http://127.0.0.1:{port}"
    boto3.client(
        "s3",
        endpoint_url=endpoint,
        region_name="us-east-1",
        aws_access_key_id="minioadmin",
        aws_secret_access_key="minioadmin",
    ).create_bucket(Bucket="cogniguard")

    with open(ENV_FILE, "w", encoding="utf-8") as f:
        f.write(f"KAFKA_BOOTSTRAP={node.host}:{node.port}\nS3_ENDPOINT={endpoint}\n")
    print(f"kafka {node.host}:{node.port}  s3 {endpoint}", flush=True)

    done = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: done.set())
    while not done.wait(0.5):
        broker.poll(0)
    server.stop()


if __name__ == "__main__":
    main()
