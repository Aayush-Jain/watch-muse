"""WebSocket hub for real-time state, approval, and proactive alert broadcasts."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

from fastapi import WebSocket


class WebSocketHub:
    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()
        self._lock = asyncio.Lock()
        self.avatar_state: str = "idle"
        self.status_message: str = "Ready"

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        async with self._lock:
            self._connections.add(ws)
        await self.send_one(
            ws,
            {
                "type": "state",
                "avatar_state": self.avatar_state,
                "status_message": self.status_message,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            },
        )

    async def disconnect(self, ws: WebSocket) -> None:
        async with self._lock:
            self._connections.discard(ws)

    async def send_one(self, ws: WebSocket, payload: dict[str, Any]) -> None:
        try:
            await ws.send_json(payload)
        except Exception:
            await self.disconnect(ws)

    async def broadcast(self, event_type: str, data: dict[str, Any] | None = None) -> None:
        payload: dict[str, Any] = {
            "type": event_type,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        if data:
            payload.update(data)

        async with self._lock:
            targets = list(self._connections)

        dead: list[WebSocket] = []
        for ws in targets:
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)

        if dead:
            async with self._lock:
                for ws in dead:
                    self._connections.discard(ws)

    async def set_avatar_state(self, state: str, message: str = "") -> None:
        self.avatar_state = state
        self.status_message = message or state.capitalize()
        await self.broadcast(
            "state",
            {
                "avatar_state": self.avatar_state,
                "status_message": self.status_message,
            },
        )

    @property
    def client_count(self) -> int:
        return len(self._connections)
