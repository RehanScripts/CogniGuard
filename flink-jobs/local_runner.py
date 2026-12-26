"""Feature engine without Flink, for laptops that cannot spare the memory for a cluster.

Consumes the same four topics and calls the same `sinks.process_record` as
`feature_engine.py`, so the features that end up in Redis are identical. What it gives up is
everything Flink is there for: parallelism, checkpoints and recovery.

    python flink-jobs/local_runner.py
"""

from __future__ import annotations

import json
import logging
import os
import signal

import boto3
import redis
import sinks
from botocore.client import Config
from confluent_kafka import Consumer

logger = logging.getLogger("cogniguard.local_runner")

KEY_FIELD = sinks._KEY_FIELD


def main() -> None:
    logging.basicConfig(level="INFO")
    store = redis.Redis.from_url(
        os.environ.get("REDIS_URL", "redis://localhost:6379/0"), decode_responses=True
    )
    s3 = boto3.client(
        "s3",
        endpoint_url=os.environ.get("S3_ENDPOINT", "http://localhost:9000"),
        aws_access_key_id=os.environ.get("AWS_ACCESS_KEY_ID", "minioadmin"),
        aws_secret_access_key=os.environ.get("AWS_SECRET_ACCESS_KEY", "minioadmin"),
        config=Config(signature_version="s3v4"),
        region_name="us-east-1",
    )
    bucket = os.environ.get("S3_BUCKET", "cogniguard")
    consumer = Consumer(
        {
            "bootstrap.servers": os.environ.get("KAFKA_BOOTSTRAP", "localhost:9092"),
            "group.id": "cogniguard-feature-engine",
            "auto.offset.reset": "earliest",
        }
    )
    consumer.subscribe(list(KEY_FIELD))

    running = True

    def stop(*_: object) -> None:
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    logger.info("feature engine (local) consuming %s", ", ".join(KEY_FIELD))
    try:
        while running:
            msg = consumer.poll(0.5)
            if msg is None:
                continue
            if msg.error():
                logger.warning("consumer: %s", msg.error())
                continue
            payload = json.loads(msg.value())
            key = str(payload.get(KEY_FIELD[msg.topic()], ""))
            sinks.process_record(store, s3, bucket, msg.topic(), key, payload)
    finally:
        consumer.close()


if __name__ == "__main__":
    main()
