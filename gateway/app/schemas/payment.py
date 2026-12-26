"""Payment scoring contracts."""

from typing import Literal

from pydantic import BaseModel, Field

from .behavior import BehaviorPayload
from .decision import DecisionResponse

TransferType = Literal["IMPS", "NEFT", "RTGS", "UPI"]


class PaymentScoreRequest(BaseModel):
    amount: float = Field(gt=0, le=10_000_000, allow_inf_nan=False)
    beneficiary_id: str | None = None
    beneficiary_vpa: str | None = None
    transfer_type: TransferType = "UPI"
    channel: Literal["web", "mobile"] = "mobile"
    behavior: BehaviorPayload  # signed, session-bound (Bearer JWT carries the session)


class PaymentScoreResponse(DecisionResponse):
    base_score: float = 0.0  # pre-amplifier 0..100
    transaction_id: str | None = None
    status: str | None = None  # see services/settlement.py
    # entity_type is always "transaction" on this path


class PaymentStepUpVerifyRequest(BaseModel):
    """Resolves a pending transaction's step-up challenge -- same shape as
    `auth.StepUpVerifyRequest`, kept separate since it resumes a `Transaction`, not a
    login `Session`."""

    challenge_id: str
    otp_or_assertion: str  # OTP code (demo) or factor assertion
