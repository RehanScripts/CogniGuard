"""Most integration tests skip themselves when Postgres/Redis/Kafka/S3 are not reachable, so
the unit tests stay runnable on a laptop. That must never happen silently in CI: with
REQUIRE_LIVE_INFRA=1 a missing service aborts the run instead."""

import os

import pytest


def pytest_sessionstart(session):
    if os.environ.get("REQUIRE_LIVE_INFRA") != "1":
        return
    from app.kafka_client import ping as kafka_ping
    from app.main import _db_ping
    from app.redis_client import ping as redis_ping
    from app.s3_client import ping as s3_ping

    checks = {"postgres": _db_ping, "redis": redis_ping, "kafka": kafka_ping, "s3": s3_ping}
    down = [name for name, ping in checks.items() if not ping()]
    if down:
        pytest.exit(f"REQUIRE_LIVE_INFRA=1 but unreachable: {', '.join(down)}", returncode=1)
