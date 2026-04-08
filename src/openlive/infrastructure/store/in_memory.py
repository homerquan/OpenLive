from __future__ import annotations

import asyncio

from openlive.domain.models import SessionState


class InMemorySessionStore:
    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._sessions: dict[str, SessionState] = {}

    async def save(self, session: SessionState) -> None:
        async with self._lock:
            self._sessions[session.id] = session

    async def get(self, session_id: str) -> SessionState | None:
        async with self._lock:
            return self._sessions.get(session_id)

    async def delete(self, session_id: str) -> None:
        async with self._lock:
            self._sessions.pop(session_id, None)
