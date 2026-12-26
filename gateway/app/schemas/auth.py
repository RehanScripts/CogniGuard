"""Auth request/response contracts."""

from typing import Literal

from pydantic import BaseModel, Field

from .behavior import BehaviorPayload


class RegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=8, max_length=128)
    email: str | None = None
    full_name: str | None = None


class LoginRequest(BaseModel):
    username: str
    password: str
    behavior: BehaviorPayload  # signed, session-bound
    captcha_token: str | None = None


class StepUpVerifyRequest(BaseModel):
    challenge_id: str
    otp_or_assertion: str  # OTP code (demo) or factor assertion


class ResendRequest(BaseModel):
    challenge_id: str


class ConsentRequest(BaseModel):
    """Ownership is proven by a session (Bearer token) or, before the first login, by the
    account password."""

    username: str
    password: str | None = None
    action: Literal["GRANT", "WITHDRAW"]
    consent_version: str | None = None


class EmailVerifyRequest(BaseModel):
    challenge_id: str
    otp_code: str


class NonceResponse(BaseModel):
    nonce: str
    signing_key: str  # hex; HMAC key valid for this nonce only
    expires_at: str
