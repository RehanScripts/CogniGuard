"""Shared steps for the live-stack integration tests. They go through the public API the way
a client does: register, confirm the emailed code, consent, log in, pass a step-up if the
risk engine asks for one."""

from __future__ import annotations

import datetime as dt
import uuid

from fastapi.testclient import TestClient

from app.redis_client import redis_client
from app.schemas.behavior import ActionBlock, BehaviorPayload, DeviceInfo, KeyEvent, KeystrokeBlock
from app.services import integrity
from app.utils import security

PASSWORD = "Passw0rd!1"


def typed_keys(n: int = 12, *, hold: float = 80, flight: float = 120) -> list[KeyEvent]:
    """A plausible human rhythm: small, non-constant variation around the given averages."""
    events, t = [], 0.0
    for i in range(n):
        up = t + hold + (i % 3 - 1) * 6
        events.append(KeyEvent(key="x", down=t, up=up))
        t = up + flight + (i % 5 - 2) * 14
    return events


def signed_behavior(
    client: TestClient,
    *,
    device_fp: str,
    seq: int,
    action: str = "LOGIN",
    keys: list[KeyEvent] | None = None,
    **device,
) -> dict:
    nonce = client.get("/api/v1/auth/nonce").json()["nonce"]
    keys = typed_keys() if keys is None else keys
    payload = BehaviorPayload(
        channel="web",
        source="web_sdk",
        nonce=nonce,
        seq=seq,
        ts=dt.datetime.now(dt.timezone.utc).isoformat(),
        integrity_sig="placeholder",
        device=DeviceInfo(fingerprint=device_fp, ua="pytest", platform="web", **device),
        action=ActionBlock(type=action),
        keystroke=KeystrokeBlock(events=keys, field_id="username") if keys else None,
    )
    payload.integrity_sig = integrity.compute_signature(payload)
    return payload.model_dump()


def otp_for(challenge_id: str) -> str:
    code = redis_client.get(f"otp:{challenge_id}")
    assert code is not None, "no one-time code was issued for this challenge"
    return code


def create_customer(client: TestClient, username: str, password: str = PASSWORD) -> None:
    r = client.post("/api/v1/auth/register", json={"username": username, "password": password})
    assert r.status_code == 201, r.text
    challenge_id = r.json()["challenge_id"]
    r = client.post(
        "/api/v1/auth/register/verify-email",
        json={"challenge_id": challenge_id, "otp_code": otp_for(challenge_id)},
    )
    assert r.status_code == 200, r.text
    r = client.post(
        "/api/v1/auth/consent",
        json={"username": username, "password": password, "action": "GRANT"},
    )
    assert r.status_code == 200, r.text


def open_session(
    client: TestClient, username: str, behavior: dict, password: str = PASSWORD, **headers
) -> tuple[str, str]:
    """Log in and return (session_token, session_id), answering a one-time code challenge."""
    r = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password, "behavior": behavior},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    if body["action"] == "verify":
        challenge_id = body["step_up"]["challenge_id"]
        r = client.post(
            "/api/v1/auth/step-up/verify",
            json={"challenge_id": challenge_id, "otp_or_assertion": otp_for(challenge_id)},
        )
        assert r.status_code == 200, r.text
        body = r.json()
    assert body["action"] == "allow", body
    token = body["session_token"]
    return token, security.decode_jwt(token)["session_id"]


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def unique(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"
