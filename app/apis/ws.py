"""WebSocket endpoint and ConnectionManager dependency for real-time broadcasts."""

import hmac

from fastapi import APIRouter, Query, Request, WebSocket, WebSocketDisconnect

from app.config import Settings
from app.database.db import open_connection
from app.realtime.manager import (
    ConnectionManager,
    EVENT_SESSION_UPDATED,
    EVENT_STATS_UPDATED,
    ROLE_HOST,
    STATS_ROLES,
    VALID_ROLES,
)
from app.services import session_service, stats_service
from app.services.session_service import SessionNotFoundError

WS_CLOSE_INVALID_ROLE = 4000
WS_CLOSE_UNAUTHORIZED = 4001
WS_CLOSE_SESSION_NOT_FOUND = 4004

router = APIRouter(tags=["realtime"])


def get_ws_manager(request: Request) -> ConnectionManager:
    """Retrieve the shared ConnectionManager attached to app.state."""
    return request.app.state.ws_manager


def _is_valid_host_pin(pin: str | None, settings: Settings) -> bool:
    """Verify host WebSocket PIN using constant-time comparison; fail closed if unconfigured."""
    if not settings.host_pin or pin is None:
        return False
    return hmac.compare_digest(pin, settings.host_pin)


@router.websocket("/ws/sessions/{session_id}")
async def session_websocket_endpoint(websocket: WebSocket, session_id: str, role: str | None = Query(default=None), pin: str | None = Query(default=None)) -> None:
    """Handle real-time WebSocket connections for participant, host, and screen roles."""
    settings: Settings = websocket.app.state.settings
    manager: ConnectionManager = websocket.app.state.ws_manager

    if role not in VALID_ROLES:
        await websocket.close(code=WS_CLOSE_INVALID_ROLE, reason="Invalid role")
        return

    if role == ROLE_HOST and not _is_valid_host_pin(pin, settings):
        await websocket.close(code=WS_CLOSE_UNAUTHORIZED, reason="Invalid or missing Host PIN")
        return

    conn = open_connection(settings.db_path)
    try:
        initial_state = session_service.get_session_state(conn, session_id, settings.static_dir)
        initial_stats = stats_service.build_session_stats(conn, session_id) if role in STATS_ROLES else None
        if initial_stats is not None and role != ROLE_HOST:
            initial_stats = stats_service.for_screen(initial_stats)
    except SessionNotFoundError:
        await websocket.close(code=WS_CLOSE_SESSION_NOT_FOUND, reason="Session not found")
        return
    finally:
        conn.close()

    await websocket.accept()
    await manager.connect(session_id, role, websocket)
    try:
        await websocket.send_json({"event": EVENT_SESSION_UPDATED, "data": initial_state.model_dump()})
        if initial_stats is not None:
            await websocket.send_json({"event": EVENT_STATS_UPDATED, "data": initial_stats.model_dump()})

        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        manager.disconnect(session_id, role, websocket)
