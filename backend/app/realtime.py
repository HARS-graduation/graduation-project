"""WebSocket fan-out for live tracking frames and fight alerts."""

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
FIGHT_UNSUPPORTED_MESSAGE = {
    "error": {
        "code": "unsupported_message",
        "message": "Send 'ping' for heartbeat; fight alerts are server-pushed.",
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


class FightConnectionManager:
    """Fan fight alerts out to global and camera-scoped subscribers."""

    def __init__(self) -> None:
        self._global: set[WebSocket] = set()
        self._cameras: dict[str, set[WebSocket]] = {}

    async def connect_global(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self._global.add(websocket)

    async def connect_camera(self, camera_id: str, websocket: WebSocket) -> None:
        await websocket.accept()
        self._cameras.setdefault(camera_id, set()).add(websocket)

    def disconnect_global(self, websocket: WebSocket) -> None:
        self._global.discard(websocket)

    def disconnect_camera(self, camera_id: str, websocket: WebSocket) -> None:
        group = self._cameras.get(camera_id)
        if group is None:
            return
        group.discard(websocket)
        if not group:
            self._cameras.pop(camera_id, None)

    def _drop(self, websocket: WebSocket) -> None:
        self._global.discard(websocket)
        for camera_id, group in list(self._cameras.items()):
            group.discard(websocket)
            if not group:
                self._cameras.pop(camera_id, None)

    async def handle_client_message(
        self, websocket: WebSocket, message: dict[str, Any]
    ) -> None:
        text = message.get("text")
        if isinstance(text, str) and text.strip().lower() == "ping":
            await websocket.send_json(HEARTBEAT_REPLY)
            return
        await websocket.send_json(FIGHT_UNSUPPORTED_MESSAGE)

    async def broadcast(self, camera_id: str, payload: dict[str, Any]) -> None:
        targets = set(self._global)
        targets.update(self._cameras.get(camera_id, ()))
        for websocket in targets:
            try:
                await websocket.send_json(payload)
            except Exception:
                self._drop(websocket)
