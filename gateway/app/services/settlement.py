"""Moves the money once the decision layer says a transfer may proceed.

A transfer ends up in one of these states:

    allowed    settled: the balance was debited exactly once
    cooling    approved, but held until its cooling-off period ends; the customer can still
               cancel, which is the whole point of the hold in a coercion scam
    pending    waiting for a step-up challenge
    blocked    refused
    cancelled  withdrawn by the customer while pending or cooling
    failed     approved, but the balance no longer covered it

There is no scheduler in the demo stack: a hold that has expired is released the next time
the customer's accounts or transactions are read, or by ``python -m app.jobs.settle``.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from ..models.beneficiary import UserBeneficiary
from ..models.transaction import Transaction
from ..models.user import Account
from . import event_producer

ALLOWED, COOLING, PENDING = "allowed", "cooling", "pending"
BLOCKED, CANCELLED, FAILED = "blocked", "cancelled", "failed"


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def cooling_until(txn: Transaction) -> dt.datetime | None:
    raw = (txn.decision_reason or {}).get("cooling_until")
    return dt.datetime.fromisoformat(raw) if raw else None


def approve(db: DbSession, txn: Transaction) -> str:
    """Settle an approved transfer, or hold it if a cooling-off period still runs. The
    caller commits. Returns the resulting status."""
    until = cooling_until(txn)
    if until is not None and until > _now():
        txn.status = COOLING
        return COOLING
    return _settle(db, txn)


def _settle(db: DbSession, txn: Transaction) -> str:
    # Row lock: two transfers settling at once must not both see the old balance.
    account = db.scalar(
        select(Account).where(Account.account_id == txn.account_id).with_for_update()
    )
    amount = Decimal(str(txn.amount))
    txn.completed_at = _now()
    if account is None or Decimal(str(account.balance or 0)) < amount:
        txn.status = FAILED
        return FAILED
    account.balance = Decimal(str(account.balance)) - amount
    txn.status = ALLOWED

    link = db.scalar(
        select(UserBeneficiary).where(
            UserBeneficiary.user_id == txn.user_id,
            UserBeneficiary.beneficiary_id == txn.beneficiary_id,
        )
    )
    if link is not None:
        link.transfer_count = (link.transfer_count or 0) + 1
        link.total_amount_sent = Decimal(str(link.total_amount_sent or 0)) + amount
        link.cooling_until = None

    # The feature engine learns "known payee" and spending habits from this event, so it is
    # sent only for money that actually moved.
    event_producer.emit_transaction_event(
        user_id=str(txn.user_id),
        transaction_id=str(txn.transaction_id),
        amount=float(amount),
        beneficiary_id=str(txn.beneficiary_id) if txn.beneficiary_id else None,
        transfer_type=txn.transfer_type or "UPI",
        is_new_payee=bool(txn.is_new_payee),
    )
    return ALLOWED


def release_due(db: DbSession, user_id: uuid.UUID | None = None) -> int:
    """Settle held transfers whose cooling-off period has ended."""
    query = select(Transaction).where(Transaction.status == COOLING)
    if user_id is not None:
        query = query.where(Transaction.user_id == user_id)
    released = 0
    for txn in db.scalars(query.with_for_update(skip_locked=True)).all():
        until = cooling_until(txn)
        if until is None or until <= _now():
            _settle(db, txn)
            released += 1
    db.commit()
    return released


def cancel(db: DbSession, user_id: uuid.UUID, transaction_id: str) -> Transaction:
    """LookupError if it is not this customer's transfer, ValueError if it is too late."""
    try:
        tid = uuid.UUID(transaction_id)
    except ValueError:
        raise LookupError("transaction not found") from None
    txn = db.scalar(select(Transaction).where(Transaction.transaction_id == tid).with_for_update())
    if txn is None or txn.user_id != user_id:
        raise LookupError("transaction not found")
    if txn.status not in (COOLING, PENDING):
        raise ValueError(f"a transfer that is {txn.status} cannot be cancelled")
    txn.status = CANCELLED
    txn.completed_at = _now()
    db.commit()
    return txn
