"""In-memory WebSocket ConnectionManager grouped by session_id and role."""

from collections.abc import Iterable
from typing import Any

ROLE_PARTICIPANT = "participant"
ROLE_HOST = "host"
ROLE_SCREEN = "screen"

VALID_ROLES = (ROLE_PARTICIPANT, ROLE_HOST, ROLE_SCREEN)
ALL_ROLES = VALID_ROLES
STATS_ROLES = (ROLE_HOST, ROLE_SCREEN)

EVENT_SESSION_UPDATED = "session_updated"
EVENT_STATS_UPDATED = "stats_updated"


class ConnectionManager:
    """Manage active WebSocket connections per session and role with safe dead-socket cleanup."""

    def __init__(self) -> None:
        self._connections: dict[str, dict[str, set[Any]]] = {}

    async def connect(self, session_id: str, role: str, websocket: Any) -> None:
        """Register an accepted WebSocket connection under a session and role."""
        session_roles = self._connections.setdefault(session_id, {})
        role_sockets = session_roles.setdefault(role, set())
        role_sockets.add(websocket)

    def disconnect(self, session_id: str, role: str, websocket: Any) -> None:
        """Remove a WebSocket connection and prune empty role/session buckets."""
        session_roles = self._connections.get(session_id)
        if session_roles is None:
            return

        role_sockets = session_roles.get(role)
        if role_sockets is not None:
            role_sockets.discard(websocket)
            if not role_sockets:
                del session_roles[role]

        if not session_roles:
            del self._connections[session_id]

    def active_connection_count(self, session_id: str) -> int:
        """Return total number of active WebSocket connections for a session."""
        session_roles = self._connections.get(session_id)
        if session_roles is None:
            return 0
        return sum(len(sockets) for sockets in session_roles.values())

    async def broadcast_stats(self, session_id: str, host_stats: Any, screen_stats: Any) -> None:
        """Send the full stats to host sockets and the redacted copy to screen sockets."""
        await self.broadcast_to_roles(session_id, (ROLE_HOST,), EVENT_STATS_UPDATED, host_stats.model_dump())
        await self.broadcast_to_roles(session_id, (ROLE_SCREEN,), EVENT_STATS_UPDATED, screen_stats.model_dump())

    async def broadcast_to_roles(self, session_id: str, roles: Iterable[str], event: str, data: dict) -> None:
        """Broadcast a JSON event payload to all sockets in the specified roles for a session."""
        session_roles = self._connections.get(session_id)
        if not session_roles:
            return

        message = {"event": event, "data": data}
        for role in roles:
            sockets = session_roles.get(role)
            if not sockets:
                continue
            dead_sockets: list[Any] = []
            for websocket in list(sockets):
                try:
                    await websocket.send_json(message)
                except Exception:
                    dead_sockets.append(websocket)
            for dead_ws in dead_sockets:
                self.disconnect(session_id, role, dead_ws)
