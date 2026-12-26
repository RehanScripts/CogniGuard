"""Payment scoring orchestration: integrity verify -> resolve beneficiary -> emit
transaction_event -> build
`TxnContext` -> stacked score with amplifiers -> risk×action decide -> step-up factor if
`verify` -> transaction-fraud-layer controls -> persist + emit + return.

`is_new_payee` for scoring comes from `feature_reader.read_bundle`'s Redis
`known_beneficiaries` check (the same signal `FeatureBundle.txn.is_new_payee` already
uses), not from whether the Postgres `UserBeneficiary` row was just created here --
Flink (not this request) is what eventually adds a beneficiary to that Redis set once it
processes the `transaction_events` topic, so the two systems are deliberately read
separately: Postgres `UserBeneficiary.added_at` is the only place `payee_age_minutes`
(an amplifier input Redis doesn't track at all) can come from.
"""

from __future__ import annotations

import datetime as dt
import json
import time
import uuid

from fastapi import BackgroundTasks
from redis import Redis
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from ..models.beneficiary import Beneficiary, UserBeneficiary
from ..models.scoring import AuthChallenge
from ..models.session import Session as SessionModel
from ..models.transaction import Transaction
from ..models.user import Account, User
from ..schemas.features import FeatureReadContext
from ..schemas.payment import (
    PaymentScoreRequest,
    PaymentScoreResponse,
    PaymentStepUpVerifyRequest,
)
from ..schemas.scoring import ReasonCode
from ..scoring import shadow, stack
from ..scoring.amplifiers import NEW_PAYEE_AMOUNT_NO_HISTORY, NEW_PAYEE_AMOUNT_RATIO, TxnContext
from ..scoring.registry import Registry
from ..utils import fingerprint
from . import audit, case_mgmt, event_producer, feature_reader, integrity, settlement
from .adaptive_auth import accepts_assertion, select_factor
from .decision_engine import decide
from .otp import generate_otp, send_otp_email
from .policy import active_policy
from .txn_fraud_layer import resolve_controls

LARGE_AMOUNT_FALLBACK = 50_000.0  # large for anyone, whatever their history


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _k_session_risk(session_id: str) -> str:
    return f"session:risk:{session_id}"


def _k_txn_stepup(challenge_id: str) -> str:
    return f"txn_stepup:{challenge_id}"


def _k_new_payees_recent(user_id: str) -> str:
    return f"user:{user_id}:new_payees_recent"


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


def _resolve_beneficiary(
    db: DbSession, user_id: uuid.UUID, beneficiary_id: str | None, beneficiary_vpa: str | None
) -> tuple[Beneficiary | None, UserBeneficiary | None, bool]:
    """Find-or-create the `Beneficiary`/`UserBeneficiary` rows. The returned bool is
    whether the `UserBeneficiary` relationship was just created by this call -- i.e.
    this transaction *is* the "new payee" moment in the system of record. (The
    Redis-derived `bundle.txn.is_new_payee` used for scoring is a separate, eventually-
    consistent signal -- see module docstring.)"""
    if beneficiary_id is None and beneficiary_vpa is None:
        return None, None, False

    beneficiary = None
    if beneficiary_id:
        try:
            beneficiary = db.get(Beneficiary, uuid.UUID(beneficiary_id))
        except ValueError:
            beneficiary = None
    if beneficiary is None and beneficiary_vpa:
        beneficiary = db.scalar(
            select(Beneficiary).where(Beneficiary.account_number == beneficiary_vpa)
        )
    if beneficiary is None:
        beneficiary = Beneficiary(
            account_number=beneficiary_vpa or beneficiary_id,
            name=beneficiary_vpa,  # what the customer typed; UPI name lookup is out of scope
            beneficiary_type="UPI" if beneficiary_vpa else "BANK",
        )
        db.add(beneficiary)
        db.flush()

    user_beneficiary = db.scalar(
        select(UserBeneficiary).where(
            UserBeneficiary.user_id == user_id,
            UserBeneficiary.beneficiary_id == beneficiary.beneficiary_id,
        )
    )
    just_created = user_beneficiary is None
    if user_beneficiary is None:
        user_beneficiary = UserBeneficiary(
            user_id=user_id, beneficiary_id=beneficiary.beneficiary_id
        )
        db.add(user_beneficiary)
        db.flush()
    db.commit()
    return beneficiary, user_beneficiary, just_created


def _action_type(is_new_payee: bool, amount: float, daily_avg_amount: float) -> str:
    if not is_new_payee:
        return "transfer_known_payee_small"
    if daily_avg_amount <= 0:
        is_large = amount >= NEW_PAYEE_AMOUNT_NO_HISTORY
    else:
        is_large = (
            amount > NEW_PAYEE_AMOUNT_RATIO * daily_avg_amount or amount >= LARGE_AMOUNT_FALLBACK
        )
    return "transfer_new_payee_large" if is_large else "transfer_known_payee_small"


def _refused(session: SessionModel, redis: Redis, code: str) -> PaymentScoreResponse:
    """A business-rule refusal. Nothing suspicious happened, so nothing is scored and the
    session keeps the risk it already had."""
    raw = redis.get(_k_session_risk(str(session.session_id)))
    current = json.loads(raw) if raw else {}
    return PaymentScoreResponse(
        action="block",
        entity_type="transaction",
        risk_score=float(current.get("final_risk_score", 0.0)),
        risk_band=current.get("risk_band", "low"),
        reason_codes=[ReasonCode(code=code)],
    )


def score_payment(
    db: DbSession,
    redis: Redis,
    registry: Registry,
    user: User,
    session: SessionModel,
    req: PaymentScoreRequest,
    *,
    ip: str,
    asn: int | None,
    background_tasks: BackgroundTasks,
) -> tuple[int, PaymentScoreResponse]:
    started = time.perf_counter()
    policy = active_policy(redis=redis)

    ok, reason = integrity.verify(req.behavior, seq_binding=str(session.session_id), redis=redis)
    if not ok:
        return 400, PaymentScoreResponse(
            action="block",
            entity_type="transaction",
            risk_score=100.0,
            risk_band="very_high",
            reason_codes=[ReasonCode(code=reason or "INTEGRITY_REJECT")],
            integrity="INTEGRITY_REJECT",
        )

    device = fingerprint.get_or_create_device(db, req.behavior.device)
    fingerprint.get_or_create_user_device(db, user.user_id, device.device_id)
    db.commit()

    account = db.scalar(select(Account).where(Account.user_id == user.user_id))
    account_balance = float(account.balance) if account and account.balance is not None else None
    if account_balance is None or req.amount > account_balance:
        return 422, _refused(session, redis, "INSUFFICIENT_FUNDS")

    beneficiary, user_beneficiary, _ = _resolve_beneficiary(
        db, user.user_id, req.beneficiary_id, req.beneficiary_vpa
    )
    if beneficiary is None:
        return 422, _refused(session, redis, "BENEFICIARY_REQUIRED")

    transaction_id = uuid.uuid4()
    ctx = FeatureReadContext(
        behavior=req.behavior,
        device_id=str(device.device_id),
        amount=req.amount,
        beneficiary_id=str(beneficiary.beneficiary_id) if beneficiary else None,
        session_id=str(session.session_id),
    )
    bundle = feature_reader.read_bundle(
        str(user.user_id),
        ctx,
        redis=redis,
        device_trust_budgets=policy.get("device_trust"),
    )
    is_new_payee = bundle.txn.is_new_payee

    payee_age_minutes = None
    if user_beneficiary is not None and user_beneficiary.added_at is not None:
        payee_age_minutes = (_now() - user_beneficiary.added_at).total_seconds() / 60.0

    new_payee_key = _k_new_payees_recent(str(user.user_id))
    new_payee_count_recent = redis.scard(new_payee_key)
    if is_new_payee and beneficiary is not None:
        redis.sadd(new_payee_key, str(beneficiary.beneficiary_id))
        redis.expire(new_payee_key, 3600)
        new_payee_count_recent += 1

    profile = redis.hgetall(f"user:{user.user_id}:profile")
    daily_avg_amount = feature_reader.usual_amount(profile)

    txn_ctx = TxnContext(
        payee_age_minutes=payee_age_minutes,
        daily_avg_amount=daily_avg_amount,
        amount=req.amount,
        new_payee_count_recent=new_payee_count_recent,
        account_balance=account_balance,
        odd_time=bundle.txn.odd_time,
        pre_txn_dwell_ms=req.behavior.context.pre_txn_dwell_ms,
    )

    result = stack.score(bundle, policy=policy, registry=registry, txn_context=txn_ctx, redis=redis)

    action_type = _action_type(is_new_payee, req.amount, daily_avg_amount)
    decision = decide(
        result.risk_band,
        action_type,
        policy=policy,
        cold_start=bundle.cold_start,
        degraded=result.degraded_mode,
    )
    txn_controls = resolve_controls(result.risk_band, result.amplifiers, txn_ctx, policy)
    # decision_engine's RISK_ACTION_MATRIX cooling_off/reconfirm cells (e.g. low risk +
    # high stakes -> "verify + cooling-off") are a separate signal from
    # txn_fraud_layer's band/amplifier-driven trigger -- merge both in so a matrix cell
    # that calls for cooling/reconfirm isn't silently dropped just because no amplifier
    # fired and the band itself isn't high/very_high.
    if decision.cooling_off and not txn_controls.cooling_until:
        cooling_minutes = policy.get("cooling_off", {}).get("minutes", 30)
        txn_controls.cooling_until = (_now() + dt.timedelta(minutes=cooling_minutes)).isoformat()
    if decision.reconfirm and not txn_controls.reconfirm:
        txn_controls.reconfirm = policy.get("cooling_off", {}).get("reconfirm_channel", "APP_PUSH")

    # A control asks the customer something before the money moves. That needs a step to
    # stop at, so an otherwise clean transfer that trips one is verified, not just sent.
    if decision.action == "allow" and (txn_controls.manual_amount or txn_controls.coercion_check):
        decision = decision.model_copy(update={"action": "verify", "assurance": "light"})

    step_up = None
    if decision.action == "verify":
        step_up = select_factor(decision.assurance or "light", {"OTP", "MPIN"}, policy["stepup"])
        challenge = AuthChallenge(challenge_type=step_up.challenge_type, status="issued")
        db.add(challenge)
        db.flush()
        step_up.challenge_id = str(challenge.challenge_id)
        if step_up.challenge_type in ("OTP", "MPIN"):
            otp_code = generate_otp(step_up.challenge_id, redis)
            background_tasks.add_task(send_otp_email, user.email or "", otp_code)

    if txn_controls.cooling_until and user_beneficiary is not None:
        user_beneficiary.cooling_until = dt.datetime.fromisoformat(txn_controls.cooling_until)

    status_map = {
        "allow": settlement.PENDING,  # approve() below settles or holds it
        "verify": settlement.PENDING,
        "block": settlement.BLOCKED,
    }
    transaction = Transaction(
        transaction_id=transaction_id,
        user_id=user.user_id,
        account_id=account.account_id if account else None,
        session_id=session.session_id,
        device_id=device.device_id,
        beneficiary_id=beneficiary.beneficiary_id if beneficiary else None,
        amount=req.amount,
        currency="INR",
        transfer_type=req.transfer_type,
        channel=req.channel,
        is_new_payee=is_new_payee,
        status=status_map[decision.action],
        transaction_risk_score=result.final_risk_score,
        decision=decision.action,
        decision_reason={
            "reason_codes": [rc.model_dump() for rc in result.reason_codes],
            "amplifiers": [a.model_dump() for a in result.amplifiers],
            "cooling_until": txn_controls.cooling_until,
            # Exactly what the model saw, so an analyst's SHAP request later explains this
            # decision and not a reconstruction of it.
            "model_features": bundle.xgb_features(result.behavior_score),
        },
    )
    db.add(transaction)
    if decision.action == "allow":
        settlement.approve(db, transaction)
    db.commit()

    response = PaymentScoreResponse(
        action=decision.action,
        entity_type="transaction",
        risk_score=result.final_risk_score,
        risk_band=result.risk_band,
        required_factors=[step_up.challenge_type] if step_up else [],
        reason_codes=result.reason_codes,
        amplifiers=result.amplifiers,
        action_sensitivity=decision.action_sensitivity,
        step_up=step_up,
        txn_controls=txn_controls,
        degraded_mode=result.degraded_mode,
        model_version=result.model_version,
        base_score=result.base_score,
        transaction_id=str(transaction_id),
        status=transaction.status,
        trust_score=result.trust_score,
        behavior_match_score=result.behavior_match_score,
        behavior_score_source=result.behavior_score_source,
        device_trust=result.device_score,
    )

    if decision.action == "verify" and step_up is not None:
        # Mirrors auth_flow.login's `stepup:{id}` blob: carries everything needed to
        # resolve this same pending transaction later (verify_payment_step_up) without
        # re-deriving risk/controls/amplifiers -- the original score stands, only the
        # action and the Transaction row's status flip on a successful step-up.
        redis.set(
            _k_txn_stepup(step_up.challenge_id),
            json.dumps(
                {
                    "user_id": str(user.user_id),
                    "transaction_id": str(transaction_id),
                    "challenge_type": step_up.challenge_type,
                    "response": response.model_dump(),
                }
            ),
            ex=300,
        )

    _write_session_risk(
        redis,
        str(session.session_id),
        risk_band=result.risk_band,
        final_risk_score=result.final_risk_score,
        action=decision.action,
    )

    _pre_score_id = uuid.uuid4()
    # Request received to decision made, password hashing included; what the budgets cover.
    result.latency_ms = round((time.perf_counter() - started) * 1000)
    background_tasks.add_task(
        audit.persist_scoring_outcome,
        db,
        result,
        response,
        entity_type="transaction",
        entity_id=transaction_id,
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
        txn_context=txn_ctx,
        entity_type="transaction",
        entity_id=transaction_id,
        user_id=user.user_id,
    )
    background_tasks.add_task(
        event_producer.emit_risk_score,
        entity_type="transaction",
        entity_id=str(transaction_id),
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
        entity_type="transaction",
        entity_id=str(transaction_id),
        user_id=str(user.user_id),
        action=decision.action,
        required_factors=response.required_factors,
        reason_codes=[rc.model_dump() for rc in result.reason_codes],
    )
    background_tasks.add_task(
        case_mgmt.maybe_open_case,
        db,
        user_id=user.user_id,
        transaction_id=transaction_id,
        risk_band=result.risk_band,
        action=decision.action,
        reason_codes=[rc.model_dump() for rc in result.reason_codes],
    )

    return 200, response


def verify_payment_step_up(
    db: DbSession,
    redis: Redis,
    req: PaymentStepUpVerifyRequest,
    user: User,
    *,
    background_tasks: BackgroundTasks,
) -> tuple[int, PaymentScoreResponse]:
    """Resolves a pending transaction's step-up: the original score stands -- only the action and the
    `Transaction` row's status flip on success/exhaustion, nothing is re-scored."""
    raw = redis.get(_k_txn_stepup(req.challenge_id))
    if raw is None or json.loads(raw)["user_id"] != str(user.user_id):
        return 404, PaymentScoreResponse(
            action="block",
            entity_type="transaction",
            risk_score=100.0,
            risk_band="very_high",
            reason_codes=[ReasonCode(code="CHALLENGE_NOT_FOUND")],
        )
    state = json.loads(raw)
    stored_response = PaymentScoreResponse(**state["response"])
    transaction_id = uuid.UUID(state["transaction_id"])
    user_id = uuid.UUID(state["user_id"])
    challenge_type = state["challenge_type"]

    challenge = db.get(AuthChallenge, uuid.UUID(req.challenge_id))
    passed = accepts_assertion(
        challenge_type,
        req.otp_or_assertion,
        challenge_id=req.challenge_id,
        redis=redis,
    )

    if not passed:
        attempts = (challenge.attempts if challenge is not None else 0) + 1
        if challenge is not None:
            challenge.attempts = attempts
        max_attempts = active_policy(redis=redis)["stepup"].get("max_attempts", 3)

        if attempts >= max_attempts:
            # Exhausted retries -> escalate to block + alert, same as login's step-up
            # .
            if challenge is not None:
                challenge.status = "failed"
                challenge.resolved_at = _now()
            transaction = db.get(Transaction, transaction_id)
            if transaction is not None:
                transaction.status = settlement.BLOCKED
                transaction.decision = "block"
                transaction.completed_at = _now()
            db.commit()
            redis.delete(_k_txn_stepup(req.challenge_id))
            background_tasks.add_task(
                case_mgmt.maybe_open_case,
                db,
                user_id=user_id,
                transaction_id=transaction_id,
                risk_band="very_high",
                action="block",
                reason_codes=[{"code": "STEP_UP_EXHAUSTED"}],
            )
            return 401, stored_response.model_copy(update={"action": "block"})

        db.commit()
        return 401, stored_response.model_copy(update={"action": "verify"})

    if challenge is not None:
        challenge.status = "passed"
        challenge.resolved_at = _now()

    transaction = db.get(Transaction, transaction_id)
    if transaction is None or transaction.status != settlement.PENDING:
        # Cancelled in another tab while the code was being typed.
        db.commit()
        redis.delete(_k_txn_stepup(req.challenge_id))
        return 409, stored_response.model_copy(
            update={"action": "block", "reason_codes": [ReasonCode(code="NOT_PENDING")]}
        )
    transaction.decision = "allow"
    settlement.approve(db, transaction)
    db.commit()
    if transaction.status == settlement.FAILED:
        redis.delete(_k_txn_stepup(req.challenge_id))
        return 422, stored_response.model_copy(
            update={"action": "block", "reason_codes": [ReasonCode(code="INSUFFICIENT_FUNDS")]}
        )

    redis.delete(_k_txn_stepup(req.challenge_id))

    return 200, stored_response.model_copy(update={"action": "allow", "status": transaction.status})
