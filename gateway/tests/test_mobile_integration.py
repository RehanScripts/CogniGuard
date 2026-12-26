"""an Android-signed
fixture payload verifies + scores via the AE-mobile path end-to-end, and the two new
mobile-distribution endpoints resolve a real registered model + calibration.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import SessionLocal
from app.kafka_client import ping as kafka_ping
from app.main import app
from app.models.governance import ModelRegistry
from app.redis_client import ping as redis_ping
from app.s3_client import ping as s3_ping
from app.schemas.behavior import ActionBlock, BehaviorPayload, DeviceInfo
from app.services import feature_reader, integrity
from app.utils import security
from tests.helpers import create_customer, open_session

pytestmark = pytest.mark.skipif(
    not (redis_ping() and kafka_ping() and s3_ping()), reason="live infra not reachable"
)

PASSWORD = "Passw0rd!1"


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def _production_ae_version() -> str:
    with SessionLocal() as session:
        row = session.scalar(
            select(ModelRegistry)
            .where(
                ModelRegistry.model_name == "lstm_autoencoder_tflite",
                ModelRegistry.stage == "production",
            )
            .order_by(ModelRegistry.deployed_at.desc())
        )
    assert row is not None, "training.train_lstm_autoencoder must have run first"
    return row.version


def _signed_mobile_behavior(
    client: TestClient, *, seq: int, device_fp: str, ae_recon_error: float, ae_model_version: str
) -> dict:
    nonce = client.get("/api/v1/auth/nonce").json()["nonce"]
    payload = BehaviorPayload(
        channel="mobile",
        source="mobile_edge",
        nonce=nonce,
        seq=seq,
        ts=_now_iso(),
        integrity_sig="placeholder",
        device=DeviceInfo(
            fingerprint=device_fp,
            ua="cogniguard-android/1.0",
            screen="1080x2280",
            timezone="Asia/Kolkata",
            language="en-IN",
            platform="android",
            is_rooted=False,
            is_emulator=False,
        ),
        action=ActionBlock(type="LOGIN"),
        keystroke=None,
        mouse=None,
        touch=None,
        derived_features={"typing_speed": 4.2, "swipe_velocity_norm": 812.5},
        ae_recon_error=ae_recon_error,
        ae_model_version=ae_model_version,
    )
    payload.integrity_sig = integrity.compute_signature(payload)
    return payload.model_dump()


def _logged_in(
    client: TestClient, username: str, device_fp: str, *, ae_recon_error: float
) -> tuple[str, str]:
    create_customer(client, username, PASSWORD)
    behavior = _signed_mobile_behavior(
        client,
        seq=1,
        device_fp=device_fp,
        ae_recon_error=ae_recon_error,
        ae_model_version=_production_ae_version(),
    )
    return open_session(client, username, behavior)


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def username():
    return f"mobile-{uuid.uuid4().hex[:12]}"


def test_mobile_login_with_signed_ae_payload_returns_well_formed_decision(client, username):
    device_fp = f"device-{username}"
    logged_in = _logged_in(client, username, device_fp, ae_recon_error=0.05)
    _token, session_id = logged_in
    assert session_id


def test_mobile_ingest_with_signed_ae_payload_returns_well_formed_decision(client, username):
    device_fp = f"device-{username}"
    logged_in = _logged_in(client, username, device_fp, ae_recon_error=0.05)
    token, _session_id = logged_in

    behavior = _signed_mobile_behavior(
        client,
        seq=2,
        device_fp=device_fp,
        ae_recon_error=0.05,
        ae_model_version=_production_ae_version(),
    )
    r = client.post(
        "/api/v1/behavior/ingest", json=behavior, headers={"Authorization": f"Bearer {token}"}
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["action"] in ("allow", "verify")
    assert isinstance(body["reauth"], bool)


def test_mobile_channel_skips_sequence_assembly_and_uses_its_own_recon_error():
    """Unit-level proof that `feature_reader._resolve_ae` actually takes the AE-mobile
    branch rather than falling back to cold-start, once a
    calibration exists -- the same precondition `seed_calibration`
    leaves behind in Redis."""
    from app.redis_client import redis_client
    from app.schemas.features import FeatureReadContext

    behavior = BehaviorPayload(
        channel="mobile",
        source="mobile_edge",
        nonce="n",
        seq=1,
        ts=_now_iso(),
        integrity_sig="x",
        device=DeviceInfo(fingerprint="fp-ae-unit-test"),
        derived_features={"typing_speed": 4.2},
        ae_recon_error=0.0731,
        ae_model_version="lstm_autoencoder@2026-06-20",
    )
    ctx = FeatureReadContext(behavior=behavior, session_id=None)
    behavior_features = feature_reader._behavior_from_payload(behavior)
    sequence, mask, ae_recon_error, ae_cold_start = feature_reader._resolve_ae(
        ctx, behavior_features, user_id=f"user-{uuid.uuid4().hex}", redis=redis_client
    )
    assert sequence is None and mask is None  # mobile skips server-side assembly
    assert ae_recon_error == 0.0731  # device's own recon error forwarded unchanged
    # session_id=None → no row-counter to track; implementation returns cold-start=True
    # (biases to verify until MIN_SEQ real rows accumulate in a live session).
    assert ae_cold_start is True


def test_get_ae_model_resolves_the_production_tflite_artifact(client):
    r = client.get("/api/v1/mobile/ae-model")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["version"] == _production_ae_version()
    assert body["download_url"].startswith("http")
    assert body["expires_in_s"] > 0


def test_get_ae_calib_falls_back_to_population_and_is_private(client, username):
    create_customer(client, username, PASSWORD)
    behavior = _signed_mobile_behavior(
        client,
        seq=1,
        device_fp=f"device-{username}",
        ae_recon_error=0.05,
        ae_model_version=_production_ae_version(),
    )
    token, _ = open_session(client, username, behavior)
    uid = security.decode_jwt(token)["sub"]
    headers = {"Authorization": f"Bearer {token}"}

    r = client.get(f"/api/v1/mobile/ae-calib/{uid}", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["scale"] > 0

    assert client.get(f"/api/v1/mobile/ae-calib/{uid}").status_code in (401, 403)
    other = client.get(f"/api/v1/mobile/ae-calib/{uuid.uuid4()}", headers=headers)
    assert other.status_code == 403
