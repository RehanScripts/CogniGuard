"""Risk router -- `GET /session/{id}` reads `session:risk:{id}` from Redis
(originated by auth_flow/payment_flow; behavior_flow keeps updating the same
key). 404 if no scoring event has happened yet for that session.
"""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from redis import Redis

from .. import deps
from ..models.session import Session as SessionModel
from ..models.user import User

router = APIRouter()


@router.get("/session/{session_id}")
def get_session_risk(
    session_id: str,
    redis: Redis = Depends(deps.get_redis),
    current: tuple[User, SessionModel] = Depends(deps.get_current_user),
) -> dict:
    if session_id != str(current[1].session_id):
        raise HTTPException(status_code=404, detail="no risk score recorded for this session")
    raw = redis.get(f"session:risk:{session_id}")
    if raw is None:
        raise HTTPException(status_code=404, detail="no risk score recorded for this session")
    return json.loads(raw)
