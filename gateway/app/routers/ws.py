"""SOC WebSocket feed: streams the `soc-feed` Redis
pub/sub channel `services/broadcaster.py` publishes to. Uses `redis.asyncio` (not the
sync `redis_client`) so a slow/idle dashboard connection never blocks the event loop
for other connected clients.
"""

from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect

from .. import deps
from ..db import SessionLocal
from ..redis_client import async_redis_client
from ..services.broadcaster import SOC_FEED_CHANNEL

router = APIRouter()


AUTH_TIMEOUT_S = 5.0
WS_UNAUTHORIZED = 4401


async def _authenticate(websocket: WebSocket) -> bool:
    """Browsers cannot set headers on a WebSocket, and a token in the URL ends up in access
    logs, so the client sends `{"token": "<analyst JWT>"}` as its first message."""

    def _check(token: str) -> None:
        with SessionLocal() as db:
            deps.resolve_analyst(token, db)

    try:
        raw = await asyncio.wait_for(websocket.receive_text(), timeout=AUTH_TIMEOUT_S)
        await asyncio.to_thread(_check, str(json.loads(raw)["token"]))
        return True
    except (asyncio.TimeoutError, HTTPException, ValueError, KeyError, TypeError):
        return False


@router.websocket("/soc-feed")
async def soc_feed(websocket: WebSocket) -> None:
    await websocket.accept()
    try:
        authenticated = await _authenticate(websocket)
    except WebSocketDisconnect:
        return
    if not authenticated:
        await websocket.close(code=WS_UNAUTHORIZED, reason="analyst token required")
        return
    await websocket.send_text('{"event_type": "ready"}')
    pubsub = async_redis_client.pubsub()
    await pubsub.subscribe(SOC_FEED_CHANNEL)
    forward = asyncio.create_task(_forward(pubsub, websocket))
    closed = asyncio.create_task(_until_closed(websocket))
    try:
        # Whichever ends first: without watching for the close, a dashboard tab that goes
        # away on a quiet day would keep its Redis subscription open until the next event.
        await asyncio.wait({forward, closed}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in (forward, closed):
            task.cancel()
        await asyncio.gather(forward, closed, return_exceptions=True)
        await pubsub.unsubscribe(SOC_FEED_CHANNEL)
        await pubsub.aclose()


async def _forward(pubsub, websocket: WebSocket) -> None:
    async for message in pubsub.listen():
        if message["type"] == "message":
            await websocket.send_text(message["data"])


async def _until_closed(websocket: WebSocket) -> None:
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        return
