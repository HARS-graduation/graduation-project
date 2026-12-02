"""WebSocket fan-out for live tracking frames."""

from __future__ import annotations

from typing import Any

from fastapi import WebSocket

HEARTBEAT_REPLY = {"type": "pong"}
UNSUPPORTED_MESSAGE = {
    "error": {
        "code": "unsupported_message",
        "message": "Send 'ping' for heartbeat; tracking frames are server-pushed.",
    }
}


class TrackingConnectionManager:
    """Keeps one subscriber set per camera and fans frames out to it."""

    def __init__(self) -> None:
        self._subscribers: dict[str, set[WebSocket]] = {}

    async def connect(self, camera_id: str, websocket: WebSocket) -> None:
        await websocket.accept()
        self._subscribers.setdefault(camera_id, set()).add(websocket)

    def disconnect(self, camera_id: str, websocket: WebSocket) -> None:
        group = self._subscribers.get(camera_id)
        if group is None:
            return
        group.discard(websocket)
        if not group:
            self._subscribers.pop(camera_id, None)

    async def handle_client_message(
        self, websocket: WebSocket, message: dict[str, Any]
    ) -> None:
        text = message.get("text")
        if isinstance(text, str) and text.strip().lower() == "ping":
            await websocket.send_json(HEARTBEAT_REPLY)
            return
        await websocket.send_json(UNSUPPORTED_MESSAGE)

    async def broadcast(self, camera_id: str, payload: dict[str, Any]) -> None:
        for websocket in list(self._subscribers.get(camera_id, ())):
            try:
                await websocket.send_json(payload)
            except Exception:
                self.disconnect(camera_id, websocket)
