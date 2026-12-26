"""Telemetry integrity verification: single-use nonce +
HMAC-SHA256 + monotonic seq + timestamp skew. Defeats capture-and-replay (RAT/MITM).

The client never holds a long-lived secret. `GET /auth/nonce` returns a single-use nonce
together with `signing_key = sha256(integrity_secret + nonce)`, which is only good for that
one nonce; the client signs `nonce || canonical(metrics) || fingerprint || ts` with it.

What this does and does not buy: a captured payload cannot be replayed, edited or attached
to another nonce. It does not prove the sender is an honest client, because anybody can ask
for a nonce; that needs device-bound keys (see the KeyStore binding in `routers/mobile.py`).

`canonical(metrics)` is a sorted-key, no-whitespace JSON dump of every `BehaviorPayload`
field that isn't itself part of the signature envelope (`nonce`/`seq`/`ts`/
`integrity_sig`) or concatenated separately (`device`, whose `fingerprint` is the one part
of it bound into the message). The TypeScript and Kotlin SDKs reproduce it byte for byte;
a shared golden vector pins all three.

Seq monotonicity needs a persistent "last seq" the documented Redis key catalog
 doesn't enumerate -- `seq:{binding}` is this module's addition
(same pattern as `policy:active`), keyed by whatever stable identity the
caller has at the time (device fingerprint pre-login, session_id once one exists).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import secrets

from redis import Redis

from ..config import settings
from ..redis_client import redis_client as _default_redis
from ..schemas.behavior import BehaviorPayload

IntegrityReason = str  # "NONCE_INVALID" | "SEQ_REPLAY" | "HMAC_MISMATCH" | "TIMESTAMP_SKEW"


def _k_nonce(nonce: str) -> str:
    return f"nonce:{nonce}"


def _k_seq(binding: str) -> str:
    return f"seq:{binding}"


def canonical_metrics(payload: BehaviorPayload) -> str:
    metrics = {
        "channel": payload.channel,
        "source": payload.source,
        "action": payload.action.model_dump(mode="json"),
        "keystroke": payload.keystroke.model_dump(mode="json") if payload.keystroke else None,
        "mouse": payload.mouse.model_dump(mode="json") if payload.mouse else None,
        "touch": payload.touch.model_dump(mode="json") if payload.touch else None,
        "derived_features": payload.derived_features,
        "ae_recon_error": payload.ae_recon_error,
        "ae_model_version": payload.ae_model_version,
        "context": payload.context.model_dump(mode="json"),
    }
    return json.dumps(metrics, sort_keys=True, separators=(",", ":"))


def signing_key(nonce: str) -> bytes:
    """The one-time HMAC key for `nonce`, handed out (hex-encoded) alongside it."""
    return hashlib.sha256((settings.integrity_secret + nonce).encode()).digest()


def compute_signature(payload: BehaviorPayload) -> str:
    key = signing_key(payload.nonce)
    msg = (
        payload.nonce + canonical_metrics(payload) + payload.device.fingerprint + payload.ts
    ).encode()
    return hmac.new(key, msg, hashlib.sha256).hexdigest()


def issue_nonce(user_id: str | None = None, *, redis: Redis = _default_redis) -> tuple[str, str]:
    nonce = secrets.token_urlsafe(16)
    expires_at = dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=settings.nonce_ttl_s)
    redis.set(_k_nonce(nonce), json.dumps({"user_id": user_id}), ex=settings.nonce_ttl_s)
    return nonce, expires_at.isoformat()


def verify(
    payload: BehaviorPayload, *, seq_binding: str, redis: Redis = _default_redis
) -> tuple[bool, IntegrityReason | None]:
    """On success, consumes the nonce (DEL) and advances the seq floor for `seq_binding`.
    Order: nonce -> seq -> HMAC -> skew."""
    nonce_key = _k_nonce(payload.nonce)
    if not redis.exists(nonce_key):
        return False, "NONCE_INVALID"

    seq_key = _k_seq(seq_binding)
    last_seq = int(redis.get(seq_key) or 0)
    if payload.seq <= last_seq:
        return False, "SEQ_REPLAY"

    expected_sig = compute_signature(payload)
    if not hmac.compare_digest(expected_sig, payload.integrity_sig):
        return False, "HMAC_MISMATCH"

    try:
        ts = dt.datetime.fromisoformat(payload.ts)
    except ValueError:
        return False, "TIMESTAMP_SKEW"
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=dt.timezone.utc)
    now = dt.datetime.now(dt.timezone.utc)
    if abs((now - ts).total_seconds()) > settings.integrity_skew_s:
        return False, "TIMESTAMP_SKEW"

    # DEL reports how many keys it removed, so of two concurrent requests carrying the same
    # nonce exactly one gets 1. The EXISTS above is only a cheap early exit.
    if redis.delete(nonce_key) != 1:
        return False, "NONCE_INVALID"
    redis.set(seq_key, payload.seq, ex=settings.nonce_ttl_s * 10)
    return True, None
