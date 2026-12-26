"""The behaviours the README promises, exercised through the public API on a live stack."""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import hmac
import json
import uuid
from concurrent.futures import ThreadPoolExecutor

import jwt as pyjwt
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import Settings, settings
from app.db import SessionLocal
from app.kafka_client import ping as kafka_ping
from app.main import app
from app.models.device import UserDevice
from app.models.transaction import Transaction
from app.redis_client import ping as redis_ping
from app.redis_client import redis_client
from app.s3_client import ping as s3_ping
from app.schemas.behavior import BehaviorPayload, KeyEvent
from app.services import auth_flow, event_producer, integrity, settlement
from app.services.decision_engine import Decision
from tests.helpers import (
    PASSWORD,
    bearer,
    create_customer,
    open_session,
    otp_for,
    signed_behavior,
    typed_keys,
    unique,
)

pytestmark = pytest.mark.skipif(
    not (redis_ping() and kafka_ping() and s3_ping()), reason="live infra not reachable"
)

MUMBAI, TALLINN = "19.07,72.87", "59.43,24.75"


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def customer(client):
    """(username, device_fp, token, session_id) for a freshly onboarded customer."""
    username, fp = unique("e2e"), unique("device")
    create_customer(client, username)
    token, session_id = open_session(client, username, signed_behavior(client, device_fp=fp, seq=1))
    return username, fp, token, session_id


def _uid(token: str) -> str:
    return pyjwt.decode(token, options={"verify_signature": False})["sub"]


def _balance(client, token) -> float:
    return client.get("/api/v1/banking/accounts", headers=bearer(token)).json()[0]["balance"]


def _pay(client, token, fp, seq, amount, payee="friend@upi", **kw):
    return client.post(
        "/api/v1/payment/score",
        headers=bearer(token),
        json={
            "amount": amount,
            "beneficiary_vpa": payee,
            "transfer_type": "UPI",
            "channel": "web",
            "behavior": signed_behavior(client, device_fp=fp, seq=seq, action="TRANSFER", **kw),
        },
    )


def _pass_step_up(client, token, body):
    challenge_id = body["step_up"]["challenge_id"]
    return client.post(
        "/api/v1/payment/step-up/verify",
        headers=bearer(token),
        json={"challenge_id": challenge_id, "otp_or_assertion": otp_for(challenge_id)},
    )


# --------------------------------------------------------------------------- telemetry


def test_client_can_sign_with_only_the_one_time_key(client):
    """What the SDKs do: HMAC with the key that came with the nonce, no shared secret."""
    issued = client.get("/api/v1/auth/nonce").json()
    body = signed_behavior(client, device_fp=unique("device"), seq=1)
    payload = BehaviorPayload(**{**body, "nonce": issued["nonce"]})
    message = (
        payload.nonce
        + integrity.canonical_metrics(payload)
        + payload.device.fingerprint
        + payload.ts
    )
    key = bytes.fromhex(issued["signing_key"])
    payload.integrity_sig = hmac.new(key, message.encode(), hashlib.sha256).hexdigest()
    assert integrity.verify(payload, seq_binding=unique("seq"), redis=redis_client) == (True, None)


def test_a_nonce_is_accepted_once_even_under_concurrency(client):
    payload = BehaviorPayload(**signed_behavior(client, device_fp=unique("device"), seq=1))

    def attempt(i):
        return integrity.verify(payload, seq_binding=f"race-{uuid.uuid4()}", redis=redis_client)[0]

    with ThreadPoolExecutor(16) as pool:
        assert sum(pool.map(attempt, range(64))) == 1


def test_telemetry_secret_cannot_mint_sessions(customer, client):
    _, _, token, _ = customer
    claims = pyjwt.decode(token, options={"verify_signature": False})
    forged = pyjwt.encode(claims, settings.integrity_secret, algorithm="HS256")
    assert client.get("/api/v1/banking/accounts", headers=bearer(forged)).status_code == 401


def test_real_deployments_refuse_default_secrets(monkeypatch):
    for name in ("JWT_SECRET", "INTEGRITY_SECRET"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(ValueError, match="JWT_SECRET, INTEGRITY_SECRET"):
        Settings(app_env="production")
    Settings(app_env="production", jwt_secret="j" * 40, integrity_secret="i" * 40)


# ------------------------------------------------------------------------------- login


def test_bot_typing_is_challenged(client):
    username, fp = unique("bot"), unique("device")
    create_customer(client, username)
    robot = [KeyEvent(key="x", down=i * 6.0, up=i * 6.0 + 3) for i in range(20)]
    r = client.post(
        "/api/v1/auth/login",
        json={
            "username": username,
            "password": PASSWORD,
            "behavior": signed_behavior(client, device_fp=fp, seq=1, keys=robot),
        },
    ).json()
    assert r["action"] != "allow"
    assert r["behavior_score_source"] == "rule"


def test_login_from_a_new_country_raises_geo_change(customer, client):
    username, _, token, _ = customer
    uid = _uid(token)
    redis_client.sadd(f"user:{uid}:known_geos", "te7ud2e")
    r = client.post(
        "/api/v1/auth/login",
        headers={"X-Demo-Geo": TALLINN},
        json={
            "username": username,
            "password": PASSWORD,
            "behavior": signed_behavior(client, device_fp=unique("stranger"), seq=1),
        },
    ).json()
    codes = {c["code"] for c in r["reason_codes"]}
    assert {"NEW_DEVICE", "GEO_CHANGE"} <= codes
    assert r["action"] == "verify"


def test_refused_attempts_do_not_teach_the_feature_store(client, monkeypatch):
    """Poisoning: the event for an unverified login must say so, and nothing about it may
    count towards enrolling the customer's typing."""
    sent = []
    monkeypatch.setattr(event_producer, "emit_login_event", lambda **kw: sent.append(kw))
    monkeypatch.setattr(
        auth_flow,
        "decide",
        lambda *a, **k: Decision(action="verify", assurance="light", action_sensitivity="medium"),
    )
    username, fp = unique("poison"), unique("device")
    create_customer(client, username)
    r = client.post(
        "/api/v1/auth/login",
        json={
            "username": username,
            "password": PASSWORD,
            "behavior": signed_behavior(client, device_fp=fp, seq=1),
        },
    ).json()
    assert [e["decision"] for e in sent] == ["verify"]
    assert r["enrollment"]["collected"] == 0

    challenge_id = r["step_up"]["challenge_id"]
    done = client.post(
        "/api/v1/auth/step-up/verify",
        json={"challenge_id": challenge_id, "otp_or_assertion": otp_for(challenge_id)},
    ).json()
    assert [e["decision"] for e in sent] == ["verify", "allow"]
    assert done["enrollment"]["collected"] == 1


def test_high_risk_login_on_a_bound_device_needs_both_factors(client, monkeypatch):
    username, fp = unique("twofa"), unique("device")
    create_customer(client, username)
    open_session(client, username, signed_behavior(client, device_fp=fp, seq=1))
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    with SessionLocal() as db:
        db.scalars(select(UserDevice).order_by(UserDevice.last_used_at.desc())).first()
        from app.models.device import Device

        device = db.scalar(select(Device).where(Device.device_fingerprint == fp))
        link = db.scalar(select(UserDevice).where(UserDevice.device_id == device.device_id))
        link.public_key = pem.decode()
        db.commit()
    monkeypatch.setattr(
        auth_flow,
        "decide",
        lambda *a, **k: Decision(action="verify", assurance="strong", action_sensitivity="high"),
    )
    r = client.post(
        "/api/v1/auth/login",
        json={
            "username": username,
            "password": PASSWORD,
            "behavior": signed_behavior(client, device_fp=fp, seq=2),
        },
    ).json()
    assert r["step_up"]["second_factor"] == "FINGERPRINT"
    challenge_id = r["step_up"]["challenge_id"]

    def answer(assertion):
        return client.post(
            "/api/v1/auth/step-up/verify",
            json={"challenge_id": challenge_id, "otp_or_assertion": assertion},
        )

    first = answer(otp_for(challenge_id))
    assert first.status_code == 200
    assert first.json()["action"] == "verify" and first.json()["session_token"] is None

    assert answer("biometric-FINGERPRINT-ok").status_code == 401  # the client just saying so

    signature = key.sign(challenge_id.encode(), padding.PKCS1v15(), hashes.SHA256())
    done = answer("keystore-sig:" + base64.b64encode(signature).decode())
    assert done.status_code == 200 and done.json()["session_token"]


def test_consent_needs_proof_of_ownership(customer, client):
    username, _, token, _ = customer
    url, body = "/api/v1/auth/consent", {"username": username, "action": "WITHDRAW"}
    assert client.post(url, json=body).status_code == 403
    assert client.post(url, json={**body, "password": "wrong-password"}).status_code == 403

    uid = _uid(token)
    redis_client.set(f"behavior:{uid}:identity_baseline", "{}")
    r = client.post(url, json=body, headers=bearer(token))
    assert r.json()["consent_status"] == "WITHDRAWN"
    assert not list(redis_client.scan_iter(f"behavior:{uid}:*"))  # erased, not just flagged


def test_nobody_can_enroll_typing_for_someone_else(customer, client):
    victim = unique("victim")
    create_customer(client, victim)
    body = {"username": victim, "behavior_vector": [1.0] * 9}
    assert client.post("/api/v1/enroll/", json=body).status_code in (401, 403)
    r = client.post("/api/v1/enroll/", json=body, headers=bearer(customer[2]))
    assert r.status_code == 403


# ------------------------------------------------------------------ continuous scoring


def test_an_idle_session_is_not_punished(customer, client):
    """Reading a page produces no telemetry. Even an enrolled customer must not be logged
    out for it."""
    _, fp, token, session_id = customer
    uid = _uid(token)
    stats = {"typing_speed": 5.0, "key_latency_avg": 120.0, "hold_time_avg": 80.0}
    redis_client.set(
        f"behavior:{uid}:identity_baseline",
        json.dumps(
            {"stats": {k: {"median": v, "mad": 1.0} for k, v in stats.items()}, "count": 10}
        ),
    )
    before = client.get(f"/api/v1/risk/session/{session_id}", headers=bearer(token)).json()
    for seq in range(2, 5):
        r = client.post(
            "/api/v1/behavior/ingest",
            headers=bearer(token),
            json=signed_behavior(client, device_fp=fp, seq=seq, action="VIEW_BALANCE", keys=[]),
        ).json()
        assert r["action"] == "allow" and not r["reauth"]
        assert r["reason_codes"][0]["code"] == "NO_NEW_SIGNAL"
    after = client.get(f"/api/v1/risk/session/{session_id}", headers=bearer(token)).json()
    assert after == before


def test_autoencoder_takes_over_once_a_session_has_enough_typing(customer, client):
    _, fp, token, _ = customer

    def ingest(seq, keys):
        return client.post(
            "/api/v1/behavior/ingest",
            headers=bearer(token),
            json=signed_behavior(client, device_fp=fp, seq=seq, action="VIEW_BALANCE", keys=keys),
        ).json()

    results = [ingest(seq, typed_keys(hold=80 + seq, flight=120 - seq)) for seq in range(2, 8)]
    assert [r["behavior_score_source"] for r in results][-1] == "ae"
    assert results[-1]["risk_band"] == "low"
    for seq in range(8, 16):  # remote-control lag: everything slow and uneven
        last = ingest(seq, typed_keys(hold=400, flight=1200))
    assert last["behavior_score_source"] == "ae"
    assert last["risk_score"] > results[-1]["risk_score"] + 20


def test_latency_is_measured(customer, client):
    from app.models.scoring import RiskScore

    with SessionLocal() as db:
        uid = uuid.UUID(_uid(customer[2]))
        row = db.scalar(select(RiskScore).where(RiskScore.user_id == uid))
        assert 0 < row.latency_ms < settings.login_latency_budget_ms * 5


def test_someone_else_at_the_keyboard_ends_an_enrolled_session(customer, client):
    username, fp, token, _ = customer
    for i in range(12):
        body = signed_behavior(client, device_fp=fp, seq=10 + i, keys=typed_keys(hold=78 + i % 4))
        token, _ = open_session(client, username, body)
    assert redis_client.exists(f"behavior:{_uid(token)}:identity_baseline")

    mine = client.post(
        "/api/v1/behavior/ingest",
        headers=bearer(token),
        json=signed_behavior(client, device_fp=fp, seq=100),
    ).json()
    assert mine["action"] == "allow", mine

    intruder = typed_keys(hold=260, flight=620)
    theirs = client.post(
        "/api/v1/behavior/ingest",
        headers=bearer(token),
        json=signed_behavior(client, device_fp=fp, seq=101, keys=intruder),
    ).json()
    assert theirs["reauth"] is True and theirs["risk_band"] == "very_high"
    assert client.get("/api/v1/banking/accounts", headers=bearer(token)).status_code == 401

    staff = client.post(
        "/api/v1/admin/login", json={"email": "admin@cogniguard.dev", "password": "Passw0rd!"}
    ).json()["token"]
    events = client.get(
        "/api/v1/admin/events",
        headers=bearer(staff),
        params={"user_id": _uid(token), "entity_type": "session"},
    ).json()
    # Two scores of one session, each with its own outcome, newest first.
    assert [e["action"] for e in events] == ["block", "allow"]


def test_session_risk_is_private(customer, client):
    _, _, token, session_id = customer
    url = f"/api/v1/risk/session/{session_id}"
    assert client.get(url).status_code in (401, 403)
    assert client.get(url, headers=bearer(token)).status_code == 200
    other = f"/api/v1/risk/session/{uuid.uuid4()}"
    assert client.get(other, headers=bearer(token)).status_code == 404


# ---------------------------------------------------------------------------- payments


def test_small_payment_moves_money_once(customer, client):
    _, fp, token, _ = customer
    start = _balance(client, token)
    r = _pay(client, token, fp, 2, 250)
    assert r.status_code == 200, r.text
    if r.json()["action"] == "verify":
        assert _balance(client, token) == start
        r = _pass_step_up(client, token, r.json())
    assert r.json()["action"] == "allow"
    assert _balance(client, token) == start - 250


def test_large_new_payee_is_held_can_be_cancelled_or_released(customer, client):
    _, fp, token, _ = customer
    start = _balance(client, token)

    def hold(seq):
        r = _pay(client, token, fp, seq, 40_000, payee=f"{unique('stranger')}@upi").json()
        assert r["action"] == "verify" and r["txn_controls"]["cooling_until"]
        assert _pass_step_up(client, token, r).json()["action"] == "allow"
        latest = client.get("/api/v1/banking/transactions", headers=bearer(token)).json()[0]
        assert latest["status"] == "cooling" and latest["cooling_until"]
        assert _balance(client, token) == start
        return latest["transaction_id"]

    first = hold(2)
    r = client.post(f"/api/v1/payment/{first}/cancel", headers=bearer(token))
    assert r.json()["status"] == "cancelled"
    again = client.post(f"/api/v1/payment/{first}/cancel", headers=bearer(token))
    assert again.status_code == 409

    second = hold(3)
    with SessionLocal() as db:
        txn = db.get(Transaction, uuid.UUID(second))
        past = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=1)
        txn.decision_reason = {**txn.decision_reason, "cooling_until": past.isoformat()}
        db.commit()
    assert _balance(client, token) == start - 40_000
    assert _balance(client, token) == start - 40_000  # released once, not on every read


def test_simultaneous_settlement_cannot_overdraw(customer, client):
    _, _, token, _ = customer
    with SessionLocal() as db:
        uid = uuid.UUID(_uid(token))
        from app.models.user import Account

        account = db.scalar(select(Account).where(Account.user_id == uid))
        ids = []
        for _ in range(5):
            txn = Transaction(
                user_id=uid, account_id=account.account_id, amount=30_000, status="pending"
            )
            db.add(txn)
            db.flush()
            ids.append(txn.transaction_id)
        db.commit()

    def settle(txn_id):
        with SessionLocal() as db:
            status = settlement.approve(db, db.get(Transaction, txn_id))
            db.commit()
            return status

    with ThreadPoolExecutor(5) as pool:
        results = list(pool.map(settle, ids))
    assert results.count("allowed") == 3 and results.count("failed") == 2
    assert _balance(client, token) == 10_000


@pytest.mark.parametrize("amount", [0, -500, 1e12])
def test_nonsense_amounts_are_rejected(customer, client, amount):
    _, fp, token, _ = customer
    assert _pay(client, token, fp, 2, amount).status_code == 422
    assert _balance(client, token) == 100_000


def test_cannot_spend_more_than_the_balance(customer, client):
    _, fp, token, _ = customer
    r = _pay(client, token, fp, 2, 100_001)
    assert r.status_code == 422
    assert r.json()["reason_codes"][0]["code"] == "INSUFFICIENT_FUNDS"


def test_only_the_payer_can_answer_or_cancel(customer, client):
    _, fp, token, _ = customer
    pending = _pay(client, token, fp, 2, 40_000, payee=f"{unique('p')}@upi").json()
    challenge_id = pending["step_up"]["challenge_id"]
    answer = {"challenge_id": challenge_id, "otp_or_assertion": otp_for(challenge_id)}

    stranger = unique("stranger")
    create_customer(client, stranger)
    login = signed_behavior(client, device_fp=unique("device"), seq=1)
    theirs, _ = open_session(client, stranger, login)

    url = "/api/v1/payment/step-up/verify"
    assert client.post(url, json=answer).status_code in (401, 403)
    assert client.post(url, json=answer, headers=bearer(theirs)).status_code == 404
    mine = client.get("/api/v1/banking/transactions", headers=bearer(token)).json()[0]
    cancel = f"/api/v1/payment/{mine['transaction_id']}/cancel"
    assert client.post(cancel, headers=bearer(theirs)).status_code == 404
