"""Register / login / step-up orchestration:

1. Track A gate: `lock:ip`/`lock:device` -> 423, never the account.
2. Integrity verify BEFORE password -> 400 `INTEGRITY_REJECT` on failure.
3. `verify_password` (Argon2id) -> `block` body (200) on failure, no scoring run.
4. Success -> emit events, read features, score, decide, pick step-up factor if `verify`.
5. Persist risk_scores/decisions off the hot path (`BackgroundTasks`); update
   `session:risk:{id}`.
6. `allow` -> JWT + `Session` row now; `verify` -> `AuthChallenge` + a `stepup:{id}`
   Redis blob carrying what's needed to finish login on success; `block` -> nothing.

Every outcome is returned as `(http_status, DecisionResponse)` -- never raises for
expected control flow -- so the router can serialize the body directly and callers
(tests) get one uniform shape regardless of branch.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import time
import uuid

from fastapi import BackgroundTasks
from redis import Redis
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from ..config import settings
from ..jobs import rtbf
from ..models.behavior import BehaviorSample
from ..models.device import UserDevice
from ..models.scoring import AuthChallenge
from ..models.session import LoginEvent
from ..models.session import Session as SessionModel
from ..models.user import Account, User
from ..schemas.auth import (
    ConsentRequest,
    LoginRequest,
    NonceResponse,
    RegisterRequest,
    StepUpVerifyRequest,
)
from ..schemas.decision import DecisionResponse, Hardening, StepUp
from ..schemas.features import FeatureReadContext
from ..schemas.scoring import ReasonCode
from ..scoring import shadow, stack
from ..scoring.registry import Registry
from ..utils import fingerprint, security
from . import (
    audit,
    case_mgmt,
    consent,
    enrollment,
    event_producer,
    feature_reader,
    hardening,
    integrity,
)
from .adaptive_auth import accepts_assertion, select_factor
from .decision_engine import decide
from .otp import generate_otp, send_otp_email, verify_otp
from .policy import active_policy

logger = logging.getLogger(__name__)

QUARANTINE_DAYS = 7


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _k_stepup(challenge_id: str) -> str:
    return f"stepup:{challenge_id}"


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


def _get_user_by_username(db: DbSession, username: str) -> User | None:
    return db.scalar(select(User).where(User.customer_ref == username))


def register(db: DbSession, req: RegisterRequest) -> User:
    """Internal registration used by seed_demo — creates user as active immediately."""
    if _get_user_by_username(db, req.username) is not None:
        raise ValueError(f"username {req.username!r} already registered")
    user = User(
        customer_ref=req.username,
        password_hash=security.hash_password(req.password),
        email=req.email,
        full_name=req.full_name,
        account_status="active",
    )
    db.add(user)
    db.flush()
    db.add(
        Account(
            user_id=user.user_id,
            account_number=f"ACC{uuid.uuid4().hex[:10].upper()}",
            account_type="savings",
            balance=100_000.00,  # demo seed balance -- no separate account-provisioning flow exists yet
            currency="INR",
            status="active",
        )
    )
    db.commit()
    return user


def initiate_registration(
    db: DbSession,
    req: RegisterRequest,
    redis: Redis,
    background_tasks: BackgroundTasks,
) -> tuple[User, str]:
    """HTTP-facing registration: creates a pending user, sends email OTP for verification."""
    if _get_user_by_username(db, req.username) is not None:
        raise ValueError(f"username {req.username!r} already registered")
    user = User(
        customer_ref=req.username,
        password_hash=security.hash_password(req.password),
        email=req.email,
        full_name=req.full_name,
        account_status="pending_email_verify",
    )
    db.add(user)
    db.flush()
    db.add(
        Account(
            user_id=user.user_id,
            account_number=f"ACC{uuid.uuid4().hex[:10].upper()}",
            account_type="savings",
            balance=100_000.00,
            currency="INR",
            status="active",
        )
    )
    db.commit()

    challenge_id = str(uuid.uuid4())
    redis.setex(
        f"reg_challenge:{challenge_id}",
        600,
        json.dumps({"user_id": str(user.user_id), "username": req.username}),
    )
    otp_code = generate_otp(challenge_id, redis, ttl=600)
    if settings.app_env == "dev":  # one-time codes never belong in a real log
        logger.info("DEV registration OTP for %s: %s", req.username, otp_code)
    background_tasks.add_task(send_otp_email, user.email or "", otp_code)
    return user, challenge_id


def verify_registration_email(
    db: DbSession, redis: Redis, challenge_id: str, otp_code: str
) -> tuple[int, dict]:
    """Verifies the email OTP issued during initiate_registration and activates the account."""
    raw = redis.get(f"reg_challenge:{challenge_id}")
    if raw is None:
        return 404, {"detail": "challenge_not_found_or_expired"}
    data = json.loads(raw)
    if not verify_otp(challenge_id, otp_code, redis):
        return 401, {"detail": "invalid_or_expired_otp"}
    user = db.get(User, uuid.UUID(data["user_id"]))
    if user is None:
        return 404, {"detail": "user_not_found"}
    user.account_status = "active"
    db.commit()
    redis.delete(f"reg_challenge:{challenge_id}")
    return 200, {"user_id": str(user.user_id), "status": "activated"}


def consent_action(
    db: DbSession, req: ConsentRequest, *, session_user_id: uuid.UUID | None = None
) -> User:
    """Raises PermissionError unless the caller proved they own the account, either with a
    session for it or with its password (the signup flow has no session yet)."""
    user = _get_user_by_username(db, req.username)
    owns = user is not None and (
        user.user_id == session_user_id
        or (
            req.password is not None
            and security.verify_password(req.password, user.password_hash or "")
        )
    )
    if not owns:
        raise PermissionError("not authorised for this account")
    if req.action == "GRANT":
        consent.grant(db, user, req.consent_version)
    else:
        consent.withdraw(db, user)
        rtbf.purge_user(db, user)  # erase right away; the job only sweeps up stragglers
        db.commit()
    return user


def issue_nonce_for(user_id: str | None = None, *, redis: Redis) -> NonceResponse:
    nonce, expires_at = integrity.issue_nonce(user_id, redis=redis)
    return NonceResponse(
        nonce=nonce, signing_key=integrity.signing_key(nonce).hex(), expires_at=expires_at
    )


def _reject(
    action: str, *, reason_code: str, hardening_action: Hardening | None, integrity_flag: str = "OK"
) -> DecisionResponse:
    return DecisionResponse(
        action=action,
        entity_type="login",
        risk_score=100.0,
        risk_band="very_high",
        reason_codes=[ReasonCode(code=reason_code)],
        hardening=hardening_action,
        integrity=integrity_flag,
    )


def login(
    db: DbSession,
    redis: Redis,
    registry: Registry,
    req: LoginRequest,
    *,
    ip: str,
    asn: int | None,
    geo: tuple[float, float] | None = None,
    background_tasks: BackgroundTasks,
) -> tuple[int, DecisionResponse]:
    started = time.perf_counter()
    policy = active_policy(redis=redis)
    device_fp = req.behavior.device.fingerprint

    lock = hardening.is_locked(ip, device_fp, redis=redis)
    if lock is not None:
        return 423, _reject("block", reason_code="LOCKOUT", hardening_action=lock)

    ok, reason = integrity.verify(req.behavior, seq_binding=device_fp, redis=redis)
    if not ok:
        h = hardening.register_failure(db, ip, device_fp, asn, policy, redis=redis)
        audit.write_audit_log(
            db,
            actor_type="system",
            actor_id=device_fp,
            action="INTEGRITY_REJECT",
            metadata={"reason": reason},
        )
        return 400, _reject(
            "block",
            reason_code=reason or "INTEGRITY_REJECT",
            hardening_action=h,
            integrity_flag="INTEGRITY_REJECT",
        )

    user = _get_user_by_username(db, req.username)
    if user is None or not security.verify_password(req.password, user.password_hash or ""):
        h = hardening.register_failure(db, ip, device_fp, asn, policy, redis=redis)
        return 200, _reject("block", reason_code="BAD_CREDENTIALS", hardening_action=h)

    # Capture the per-IP/device failure count BEFORE resetting it — the counters are gone
    # after reset but the count is a real risk signal (genuine users don't mistype their
    # own password; repeated failures suggest probing, coercion, or a stressed session).
    _ip_fails = int(redis.get(hardening._k_fail_ip(ip)) or 0)
    _dev_fails = int(redis.get(hardening._k_fail_device(device_fp)) or 0)
    _pre_login_failures = max(_ip_fails, _dev_fails)
    hardening.reset(ip, device_fp, redis=redis)

    if user.account_status != "active":
        return 200, _reject("block", reason_code="ACCOUNT_NOT_ACTIVE", hardening_action=None)

    device = fingerprint.get_or_create_device(db, req.behavior.device)
    user_device = fingerprint.get_or_create_user_device(db, user.user_id, device.device_id)
    device_key_bound = bool(user_device.public_key)
    db.commit()

    kafka_session_id = str(uuid.uuid4())
    geo_lat, geo_lon = geo if geo else (None, None)
    ctx = FeatureReadContext(
        behavior=req.behavior,
        device_id=str(device.device_id),
        session_id=kafka_session_id,
        geo_lat=geo_lat,
        geo_lon=geo_lon,
        asn=asn,
    )
    bundle = feature_reader.read_bundle(
        str(user.user_id),
        ctx,
        redis=redis,
        device_trust_budgets=policy.get("device_trust"),
    )
    bundle.login_failure_count = _pre_login_failures
    behavior_features = bundle.behavior
    result = stack.score(bundle, policy=policy, registry=registry, redis=redis)

    decision = decide(
        result.risk_band,
        "login",
        policy=policy,
        cold_start=bundle.cold_start,
        degraded=result.degraded_mode,
    )
    step_up = None
    if decision.action == "verify":
        caps = {"OTP", "MPIN"} | ({"FINGERPRINT"} if device_key_bound else set())
        step_up = select_factor(decision.assurance or "light", caps, policy["stepup"])

    # Emitted only now that the outcome is known. The feature engine learns devices,
    # locations and typing baselines from these events, so a refused attempt has to carry
    # its refusal with it.
    event_producer.emit_login_event(
        user_id=str(user.user_id),
        session_id=kafka_session_id,
        device_id=str(device.device_id),
        ip=ip,
        asn=asn,
        geo_lat=geo_lat,
        geo_lon=geo_lon,
        decision=decision.action,
    )
    if decision.action == "allow" or bundle.device.is_rooted:
        event_producer.emit_device_event(
            device_id=str(device.device_id),
            device_fingerprint=device_fp,
            os=req.behavior.device.platform,
            is_rooted=req.behavior.device.is_rooted,
            is_emulator=req.behavior.device.is_emulator,
        )
    if consent.is_capture_allowed(user):
        event_producer.emit_behavior_event(
            user_id=str(user.user_id),
            session_id=kafka_session_id,
            typing_speed=behavior_features.typing_speed,
            key_latency_avg=behavior_features.key_latency_avg,
            typing_rhythm_std=behavior_features.typing_rhythm_std,
            hold_time_avg=behavior_features.hold_time_avg,
            swipe_velocity_norm=behavior_features.swipe_velocity_norm,
            swipe_angle_dev=behavior_features.swipe_angle_dev,
            touch_pressure_avg=behavior_features.touch_pressure_avg,
            acceleration_variance=behavior_features.acceleration_variance,
            mouse_velocity_mean=behavior_features.mouse_velocity_mean,
            trusted=decision.action == "allow" and result.risk_band == "low",
        )

    # Data-driven enrollment: until a consented user has a baseline, each login that turns
    # out to be theirs contributes one sample. An `allow` counts immediately; a `verify`
    # only once the challenge is passed (see verify_step_up), otherwise someone holding
    # just the password could enroll their own typing.
    enroll_progress = None
    enroll_sample: dict | None = None
    if consent.is_capture_allowed(user):
        uid = str(user.user_id)
        required = enrollment.min_sessions(policy)
        sample = {"v": bundle.behavior_vector(), "ae": result.ae_recon_error}
        usable = bundle.has_behavior_evidence() and not enrollment.is_enrolled(uid, redis=redis)
        if usable and decision.action == "allow":
            enroll_progress = enrollment.record(
                uid, sample["v"], sample["ae"], required=required, redis=redis
            )
        else:
            enroll_progress = enrollment.progress(uid, required=required, redis=redis)
            if usable and decision.action == "verify":
                enroll_sample = sample

    response = DecisionResponse(
        action=decision.action,
        entity_type="login",
        risk_score=result.final_risk_score,
        risk_band=result.risk_band,
        required_factors=[step_up.challenge_type] if step_up else [],
        reason_codes=result.reason_codes,
        action_sensitivity=decision.action_sensitivity,
        step_up=step_up,
        degraded_mode=result.degraded_mode,
        model_version=result.model_version,
        trust_score=result.trust_score,
        behavior_match_score=result.behavior_match_score,
        behavior_score_source=result.behavior_score_source,
        device_trust=result.device_score,
        enrollment=enroll_progress,
    )

    session_row: SessionModel | None = None
    if decision.action == "allow":
        session_row = SessionModel(
            session_id=uuid.UUID(kafka_session_id),
            user_id=user.user_id,
            device_id=device.device_id,
            ip_address=ip,
            asn=asn,
            login_risk_score=result.final_risk_score,
            auth_method_used="password",
            status="active",
        )
        db.add(session_row)
        db.flush()
        token, jwt_id = security.issue_jwt(str(user.user_id), str(session_row.session_id))
        session_row.jwt_id = jwt_id
        response.session_token = token
        _write_session_risk(
            redis,
            str(session_row.session_id),
            risk_band=result.risk_band,
            final_risk_score=result.final_risk_score,
            action="allow",
        )
    elif decision.action == "verify" and step_up is not None:
        challenge = AuthChallenge(challenge_type=step_up.challenge_type, status="issued")
        db.add(challenge)
        db.flush()
        step_up.challenge_id = str(challenge.challenge_id)
        response.step_up = step_up
        redis.set(
            _k_stepup(step_up.challenge_id),
            json.dumps(
                {
                    "user_id": str(user.user_id),
                    "device_id": str(device.device_id),
                    "ip": ip,
                    "asn": asn,
                    "geo": geo,
                    "risk_band": result.risk_band,
                    "final_risk_score": result.final_risk_score,
                    "challenge_type": step_up.challenge_type,
                    "assurance": step_up.assurance,
                    # second_factor for sequential 2FA (high-risk OTP + biometric)
                    "second_factor": step_up.second_factor,
                    "kafka_session_id": kafka_session_id,
                    "enroll_sample": enroll_sample,
                }
            ),
            ex=300,
        )
        # Generate and email OTP for knowledge-factor challenges.
        if step_up.challenge_type in ("OTP", "MPIN"):
            otp_code = generate_otp(step_up.challenge_id, redis)
            background_tasks.add_task(send_otp_email, user.email or "", otp_code)
        # Audit: log STEP_UP_REQUIRED for SOC visibility.
        audit.write_audit_log(
            db,
            actor_type="system",
            actor_id=str(user.user_id),
            action="STEP_UP_REQUIRED",
            metadata={
                "challenge_id": step_up.challenge_id,
                "challenge_type": step_up.challenge_type,
                "second_factor": step_up.second_factor,
                "assurance": step_up.assurance,
                "risk_band": result.risk_band,
                "risk_score": result.final_risk_score,
            },
        )

    db.add(
        LoginEvent(
            session_id=session_row.session_id if session_row else None,
            user_id=user.user_id,
            device_id=device.device_id,
            event_type=(
                "success"
                if decision.action == "allow"
                else ("step_up" if decision.action == "verify" else "failure")
            ),
            behavior_anomaly_score=round(result.behavior_score * 100, 2),
            risk_score=result.final_risk_score,
            decision=decision.action,
        )
    )
    db.commit()

    if consent.is_capture_allowed(user):
        accepted = result.risk_band == "low" and decision.action == "allow"
        db.add(
            BehaviorSample(
                user_id=user.user_id,
                session_id=session_row.session_id if session_row else None,
                channel=req.behavior.channel,
                source=req.behavior.source,
                typing_speed=behavior_features.typing_speed,
                key_latency_avg=behavior_features.key_latency_avg,
                swipe_angle=behavior_features.swipe_angle_dev,
                touch_pressure=behavior_features.touch_pressure_avg,
                mouse_velocity=behavior_features.mouse_velocity_mean,
                accepted=accepted,
                quarantine_until=None if accepted else _now() + dt.timedelta(days=QUARANTINE_DAYS),
            )
        )
        db.commit()

    _pre_score_id = uuid.uuid4()
    # Request received to decision made, password hashing included; what the budgets cover.
    result.latency_ms = round((time.perf_counter() - started) * 1000)
    background_tasks.add_task(
        audit.persist_scoring_outcome,
        db,
        result,
        response,
        entity_type="login",
        entity_id=session_row.session_id if session_row else kafka_session_id,
        user_id=user.user_id,
        score_id=_pre_score_id,
    )
    background_tasks.add_task(
        shadow.run_and_persist,
        db,
        bundle,
        policy=policy,
        registry=registry,
        redis=redis,
        entity_type="login",
        entity_id=session_row.session_id if session_row else kafka_session_id,
        user_id=user.user_id,
    )
    background_tasks.add_task(
        event_producer.emit_risk_score,
        entity_type="login",
        entity_id=str(session_row.session_id if session_row else kafka_session_id),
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
        score_id=str(_pre_score_id),
    )
    background_tasks.add_task(
        event_producer.emit_decision,
        entity_type="login",
        entity_id=str(session_row.session_id if session_row else kafka_session_id),
        user_id=str(user.user_id),
        action=decision.action,
        required_factors=response.required_factors,
        reason_codes=[rc.model_dump() for rc in result.reason_codes],
    )
    if result.risk_band in ("high", "very_high") or decision.action == "block":
        background_tasks.add_task(
            case_mgmt.maybe_open_case,
            db,
            user_id=user.user_id,
            transaction_id=None,
            risk_band=result.risk_band,
            action=decision.action,
            reason_codes=[rc.model_dump() for rc in result.reason_codes],
        )

    return 200, response


MAX_RESENDS = 3


def resend_code(
    db: DbSession, redis: Redis, challenge_id: str, *, background_tasks: BackgroundTasks
) -> tuple[int, dict]:
    """Replace the one-time code of a pending login, payment or registration challenge."""
    raw, ttl = None, 0
    for key in (
        _k_stepup(challenge_id),
        f"txn_stepup:{challenge_id}",
        f"reg_challenge:{challenge_id}",
    ):
        if raw := redis.get(key):
            ttl = redis.ttl(key)
            break
    if raw is None or ttl <= 0:
        return 404, {"detail": "challenge_not_found_or_expired"}
    counter = f"otp_resends:{challenge_id}"
    if redis.incr(counter) > MAX_RESENDS:
        return 429, {"detail": "too_many_resends"}
    redis.expire(counter, ttl)
    user = db.get(User, uuid.UUID(json.loads(raw)["user_id"]))
    code = generate_otp(challenge_id, redis, ttl=ttl)
    background_tasks.add_task(send_otp_email, (user.email if user else None) or "", code)
    return 200, {"status": "sent"}


def verify_step_up(
    db: DbSession,
    redis: Redis,
    req: StepUpVerifyRequest,
    *,
    background_tasks: BackgroundTasks,
) -> tuple[int, DecisionResponse]:
    raw = redis.get(_k_stepup(req.challenge_id))
    if raw is None:
        return 404, _reject("block", reason_code="CHALLENGE_NOT_FOUND", hardening_action=None)
    state = json.loads(raw)

    challenge = db.get(AuthChallenge, uuid.UUID(req.challenge_id))
    second_factor = state.get("second_factor")
    # High-risk logins on a key-bound device need both factors. The one-time code is
    # checked first; the second call carries the KeyStore signature.
    on_second = bool(second_factor) and state.get("first_factor_done", False)
    challenge_type = second_factor if on_second else state["challenge_type"]
    public_key = db.scalar(
        select(UserDevice.public_key).where(
            UserDevice.user_id == uuid.UUID(state["user_id"]),
            UserDevice.device_id == uuid.UUID(state["device_id"]),
        )
    )
    passed = accepts_assertion(
        challenge_type,
        req.otp_or_assertion,
        challenge_id=req.challenge_id,
        redis=redis,
        public_key_pem=public_key,
    )

    if passed and second_factor and not on_second:
        state["first_factor_done"] = True
        redis.set(_k_stepup(req.challenge_id), json.dumps(state), keepttl=True)
        audit.write_audit_log(
            db,
            actor_type="system",
            actor_id=state["user_id"],
            action="OTP_SUCCESS",
            metadata={"challenge_id": req.challenge_id, "next_factor": second_factor},
        )
        return 200, DecisionResponse(
            action="verify",
            entity_type="login",
            risk_score=state["final_risk_score"],
            risk_band=state["risk_band"],
            required_factors=[second_factor],
            reason_codes=[ReasonCode(code="SECOND_FACTOR_REQUIRED")],
            step_up=StepUp(
                challenge_type=second_factor,
                assurance=state["assurance"],
                challenge_id=req.challenge_id,
            ),
        )

    if not passed:
        attempts = (challenge.attempts if challenge is not None else 0) + 1
        if challenge is not None:
            challenge.attempts = attempts
        max_attempts = active_policy(redis=redis)["stepup"].get("max_attempts", 3)

        # Audit: log STEP_UP_FAILED event for SOC.
        audit.write_audit_log(
            db,
            actor_type="system",
            actor_id=state["user_id"],
            action="STEP_UP_FAILED",
            metadata={
                "challenge_id": req.challenge_id,
                "challenge_type": challenge_type,
                "attempt": attempts,
                "max_attempts": max_attempts,
            },
        )

        # Exhausted retries -> escalate to block + alert.
        # Consume the step-up blob so the challenge can't be reused, mark it failed, and
        # open a case the same way the login/payment block paths do.
        if attempts >= max_attempts:
            if challenge is not None:
                challenge.status = "failed"
                challenge.resolved_at = _now()
            db.commit()
            redis.delete(_k_stepup(req.challenge_id))
            background_tasks.add_task(
                case_mgmt.maybe_open_case,
                db,
                user_id=uuid.UUID(state["user_id"]),
                transaction_id=None,
                risk_band="very_high",
                action="block",
                reason_codes=[{"code": "STEP_UP_EXHAUSTED"}],
            )
            return 401, _reject("block", reason_code="STEP_UP_EXHAUSTED", hardening_action=None)

        db.commit()
        return 401, _reject("verify", reason_code="STEP_UP_FAILED", hardening_action=None)

    user_id = uuid.UUID(state["user_id"])
    device_id = uuid.UUID(state["device_id"])
    kafka_session_id = state.get("kafka_session_id")
    session_row = SessionModel(
        session_id=uuid.UUID(kafka_session_id) if kafka_session_id else None,
        user_id=user_id,
        device_id=device_id,
        ip_address=state["ip"],
        asn=state.get("asn"),
        login_risk_score=state["final_risk_score"],
        auth_method_used=challenge_type,
        status="active",
    )
    db.add(session_row)
    db.flush()
    token, jwt_id = security.issue_jwt(str(user_id), str(session_row.session_id))
    session_row.jwt_id = jwt_id

    if challenge is not None:
        challenge.status = "passed"
        challenge.resolved_at = _now()

    factors_completed = [state["challenge_type"]] + ([second_factor] if on_second else [])
    audit.write_audit_log(
        db,
        actor_type="system",
        actor_id=str(user_id),
        action="BIOMETRIC_SUCCESS" if on_second else "OTP_SUCCESS",
        metadata={
            "challenge_id": req.challenge_id,
            "factors_completed": factors_completed,
            "risk_band": state["risk_band"],
        },
    )

    db.add(
        LoginEvent(
            session_id=session_row.session_id,
            user_id=user_id,
            device_id=device_id,
            event_type="step_up",
            risk_score=state["final_risk_score"],
            decision="allow",
        )
    )
    db.commit()

    _write_session_risk(
        redis,
        str(session_row.session_id),
        risk_band=state["risk_band"],
        final_risk_score=state["final_risk_score"],
        action="allow",
    )
    redis.delete(_k_stepup(req.challenge_id))

    # The customer proved themselves, so this device and place are theirs from now on. The
    # typing sample stays quarantined: passing a code says nothing about who was typing.
    geo_lat, geo_lon = state.get("geo") or (None, None)
    event_producer.emit_login_event(
        user_id=str(user_id),
        session_id=str(session_row.session_id),
        device_id=str(device_id),
        ip=state["ip"],
        asn=state.get("asn"),
        geo_lat=geo_lat,
        geo_lon=geo_lon,
        decision="allow",
    )

    progress = None
    if sample := state.get("enroll_sample"):
        progress = enrollment.record(
            str(user_id),
            sample["v"],
            sample["ae"],
            required=enrollment.min_sessions(redis=redis),
            redis=redis,
        )

    response = DecisionResponse(
        action="allow",
        enrollment=progress,
        entity_type="login",
        risk_score=state["final_risk_score"],
        risk_band=state["risk_band"],
        session_token=token,
    )
    return 200, response
