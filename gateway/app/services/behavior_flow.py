"""Continuous mid-session re-scoring:
integrity verify -> read features -> stacked score -> if `very_high`, terminate the
session + denylist its JWT + open a case; else update `session:risk:{id}` and let the
client carry on. Unlike `auth_flow.login`/`payment_flow.score_payment`, this does not
go through `decision_engine.decide()` / the risk×action matrix -- this is a
flat two-branch safety net on `risk_band`, not a stakes-gated action attempt.

Stored and published with `entity_type="session"`.
"""

from __future__ import annotations

import datetime as dt
import json
import time
import uuid

from fastapi import BackgroundTasks
from redis import Redis
from sqlalchemy.orm import Session as DbSession

from ..models.session import Session as SessionModel
from ..models.user import User
from ..schemas.behavior import BehaviorPayload
from ..schemas.decision import BehaviorIngestResponse, DecisionResponse
from ..schemas.features import FeatureReadContext
from ..schemas.scoring import ReasonCode
from ..scoring import embedding_store, shadow, stack
from ..scoring.registry import Registry
from ..utils import security
from . import audit, case_mgmt, consent, event_producer, feature_reader, integrity
from .policy import active_policy

_REPLAY_REASONS = {"NONCE_INVALID", "SEQ_REPLAY"}


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _k_session_risk(session_id: str) -> str:
    return f"session:risk:{session_id}"


def _write_session_risk(
    redis: Redis, session_id: str, *, risk_band: str, final_risk_score: float, action: str
) -> None:
    redis.set(
        _k_session_risk(session_id),
        json.dumps(
            {
                "risk_band": risk_band,
                "final_risk_score": final_risk_score,
                "action": action,
                "scored_at": _now().isoformat(),
            }
        ),
        ex=24 * 3600,
    )


_RISK_BASELINE_TTL_S = 90 * 24 * 3600  # 90 days
_RISK_BASELINE_ALPHA = 0.1  # EMA smoothing factor


def _k_risk_baseline(uid: str) -> str:
    return f"user:{uid}:risk_baseline"


def _update_risk_baseline(redis: Redis, uid: str, score: float) -> None:
    """EMA update of per-user risk baseline on clean (low, no step-up) sessions.
    Uses Welford-like running variance via EMA of squared deviation so a single
    Redis key stores the full distribution estimate compactly."""
    raw = redis.get(_k_risk_baseline(uid))
    if raw:
        try:
            bl = json.loads(raw)
            avg = float(bl["avg"])
            std = float(bl["std"])
            count = int(bl["count"])
        except (KeyError, TypeError, ValueError):
            avg, std, count = score, 0.0, 0
    else:
        avg, std, count = score, 0.0, 0

    alpha = _RISK_BASELINE_ALPHA
    new_avg = alpha * score + (1 - alpha) * avg
    new_var = (1 - alpha) * (std**2 + alpha * (score - avg) ** 2)
    new_std = max(new_var**0.5, 0.0)
    new_count = count + 1

    redis.set(
        _k_risk_baseline(uid),
        json.dumps({"avg": round(new_avg, 3), "std": round(new_std, 3), "count": new_count}),
        ex=_RISK_BASELINE_TTL_S,
    )


def _reject(status_reason: str) -> BehaviorIngestResponse:
    return BehaviorIngestResponse(
        action="verify",
        reauth=False,
        risk_score=100.0,
        risk_band="very_high",
        reason_codes=[ReasonCode(code=status_reason)],
        degraded_mode=False,
    )


def _no_signal(redis: Redis, session_id: str) -> BehaviorIngestResponse:
    """The customer sat still since the last tick. That is not evidence of anything, so the
    session keeps the risk it already had instead of being scored on a row of zeros."""
    raw = redis.get(_k_session_risk(session_id))
    current = json.loads(raw) if raw else {}
    return BehaviorIngestResponse(
        action="allow",
        reauth=False,
        risk_score=float(current.get("final_risk_score", 0.0)),
        risk_band=current.get("risk_band", "low"),
        reason_codes=[ReasonCode(code="NO_NEW_SIGNAL")],
        degraded_mode=False,
    )


def ingest(
    db: DbSession,
    redis: Redis,
    registry: Registry,
    user: User,
    session: SessionModel,
    payload: BehaviorPayload,
    *,
    background_tasks: BackgroundTasks,
) -> tuple[int, BehaviorIngestResponse]:
    started = time.perf_counter()
    ok, reason = integrity.verify(payload, seq_binding=str(session.session_id), redis=redis)
    if not ok:
        status_code = 409 if reason in _REPLAY_REASONS else 400
        return status_code, _reject(reason or "INTEGRITY_REJECT")

    policy = active_policy(redis=redis)

    ctx = FeatureReadContext(
        behavior=payload,
        device_id=str(session.device_id) if session.device_id else None,
        session_id=str(session.session_id),
    )
    bundle = feature_reader.read_bundle(
        str(user.user_id),
        ctx,
        redis=redis,
        device_trust_budgets=policy.get("device_trust"),
    )
    if not bundle.has_behavior_evidence():
        return 200, _no_signal(redis, str(session.session_id))
    behavior_features = bundle.behavior
    result = stack.score(bundle, policy=policy, registry=registry, redis=redis)

    if consent.is_capture_allowed(user):
        event_producer.emit_behavior_event(
            user_id=str(user.user_id),
            session_id=str(session.session_id),
            typing_speed=behavior_features.typing_speed,
            key_latency_avg=behavior_features.key_latency_avg,
            typing_rhythm_std=behavior_features.typing_rhythm_std,
            hold_time_avg=behavior_features.hold_time_avg,
            swipe_velocity_norm=behavior_features.swipe_velocity_norm,
            swipe_angle_dev=behavior_features.swipe_angle_dev,
            touch_pressure_avg=behavior_features.touch_pressure_avg,
            acceleration_variance=behavior_features.acceleration_variance,
            mouse_velocity_mean=behavior_features.mouse_velocity_mean,
            trusted=result.risk_band == "low",
        )

    very_high = result.risk_band == "very_high"
    action = "verify" if very_high else "allow"  # what the client does next: sign in again
    recorded_action = "block" if very_high else "allow"  # what happened to the session

    if very_high:
        session.status = "terminated"
        session.ended_at = _now()
        if session.jwt_id:
            security.revoke(session.jwt_id)
        db.commit()
    else:
        _write_session_risk(
            redis,
            str(session.session_id),
            risk_band=result.risk_band,
            final_risk_score=result.final_risk_score,
            action=action,
        )
        # Update per-user risk baseline only on clean low-risk sessions.
        # Step-up passed sessions are quarantined -- only `allow`
        # on low band (no step-up triggered) advances the baseline.
        if result.risk_band == "low" and action == "allow":
            _update_risk_baseline(redis, str(user.user_id), result.final_risk_score)
            # F2: Snapshot features to S3 for offline training parity.
            background_tasks.add_task(
                feature_reader.snapshot_features,
                bundle,
                None,  # s3_client resolved inside snapshot_features
                str(session.session_id),
            )
            # F4: Update per-user AE encoder embedding centroid (web only; mobile sends
            # ae_recon_error directly and has no server-side behavior_sequence).
            if bundle.behavior_sequence is not None:
                background_tasks.add_task(
                    embedding_store.embedding_match_score,
                    str(user.user_id),
                    bundle.behavior_sequence,
                    registry=registry,
                    redis=redis,
                )

    decision_response = DecisionResponse(
        action=recorded_action,
        entity_type="session",
        risk_score=result.final_risk_score,
        risk_band=result.risk_band,
        reason_codes=result.reason_codes,
        degraded_mode=result.degraded_mode,
        model_version=result.model_version,
        trust_score=result.trust_score,
        behavior_match_score=result.behavior_match_score,
        behavior_score_source=result.behavior_score_source,
        device_trust=result.device_score,
    )
    client_response = BehaviorIngestResponse(
        action=action,
        reauth=very_high,
        risk_score=result.final_risk_score,
        risk_band=result.risk_band,
        reason_codes=result.reason_codes,
        degraded_mode=result.degraded_mode,
        model_version=result.model_version,
        trust_score=result.trust_score,
        behavior_match_score=result.behavior_match_score,
        behavior_score_source=result.behavior_score_source,
        device_trust=result.device_score,
    )

    score_id = uuid.uuid4()  # shared by the stored row and the live-feed event
    result.latency_ms = round((time.perf_counter() - started) * 1000)
    background_tasks.add_task(
        audit.persist_scoring_outcome,
        db,
        result,
        decision_response,
        entity_type="session",
        entity_id=session.session_id,
        user_id=user.user_id,
        score_id=score_id,
    )
    background_tasks.add_task(
        shadow.run_and_persist,
        db,
        bundle,
        policy=policy,
        registry=registry,
        redis=redis,
        entity_type="session",
        entity_id=session.session_id,
        user_id=user.user_id,
    )
    background_tasks.add_task(
        event_producer.emit_risk_score,
        entity_type="session",
        entity_id=str(session.session_id),
        user_id=str(user.user_id),
        behavior_score=result.behavior_score,
        device_score=result.device_score,
        transaction_score=result.transaction_score,
        final_risk_score=result.final_risk_score,
        risk_band=result.risk_band,
        model_version=result.model_version,
        trust_score=result.trust_score,
        behavior_match_score=result.behavior_match_score,
        behavior_score_source=result.behavior_score_source,
        score_id=str(score_id),
    )
    background_tasks.add_task(
        event_producer.emit_decision,
        entity_type="session",
        entity_id=str(session.session_id),
        user_id=str(user.user_id),
        action=recorded_action,
        required_factors=[],
        reason_codes=[rc.model_dump() for rc in result.reason_codes],
    )
    if result.risk_band in ("high", "very_high"):
        background_tasks.add_task(
            case_mgmt.maybe_open_case,
            db,
            user_id=user.user_id,
            transaction_id=None,
            risk_band=result.risk_band,
            action=recorded_action,
            reason_codes=[rc.model_dump() for rc in result.reason_codes],
        )

    return 200, client_response
