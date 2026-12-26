"""Enrollment router -- thin, delegates to `enrollment`.

The demo path drives enrollment automatically over the first ~N login/app-open cycles
(`auth_flow.login`); this endpoint exposes the same per-cycle capture so enrollment can
be driven explicitly or tested in isolation.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from redis import Redis
from sqlalchemy.orm import Session as DbSession

from .. import deps
from ..models.session import Session as SessionModel
from ..models.user import User
from ..schemas.enrollment import EnrollRequest
from ..services import enrollment

router = APIRouter()


@router.post("/")
def enroll(
    req: EnrollRequest,
    db: DbSession = Depends(deps.get_db),
    redis: Redis = Depends(deps.get_redis),
    current: tuple[User, SessionModel] = Depends(deps.get_current_user),
) -> JSONResponse:
    if req.username != current[0].customer_ref:
        # Otherwise anyone could teach the system that *their* typing is someone else's.
        return JSONResponse({"detail": "not authorised for this account"}, status_code=403)
    status_code, response = enrollment.enroll_user(db, redis, req)
    body = response.model_dump() if hasattr(response, "model_dump") else response
    return JSONResponse(body, status_code=status_code)
