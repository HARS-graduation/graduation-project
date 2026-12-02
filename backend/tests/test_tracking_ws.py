from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import WebSocketDisconnect
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import build_app
from app.realtime import TrackingConnectionManager


def make_track(**overrides):
    track = {
        "track_id": 7,
        "global_id": "GID-0001",
        "bbox": [10.0, 20.0, 110.0, 220.0],
        "confidence": 0.92,
        "class_name": "person",
    }
    track.update(overrides)
    return track


def make_frame(**overrides):
    frame = {
        "camera_id": "CAM-001",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "frame_id": 1542,
        "frame_width": 1920,
        "frame_height": 1080,
        "tracks": [make_track()],
    }
    frame.update(overrides)
    return frame


@pytest.fixture()
def client(tmp_path):
    app = build_app(
        Settings(
            db_path=tmp_path / "tracking-ws.db",
            ingest_api_key=None,
            seed_demo_cameras=True,
        )
    )
    with TestClient(app) as test_client:
        yield test_client


def test_ws_sends_initial_latest_frame(client):
    payload = make_frame()
    assert client.post("/api/v1/tracking/ingest", json=payload).status_code == 201

    with client.websocket_connect("/api/v1/ws/tracking/CAM-001") as ws:
        initial = ws.receive_json()

    assert initial["camera_id"] == "CAM-001"
    assert initial["frame_id"] == 1542
    assert initial["frame_width"] == 1920
    assert initial["frame_height"] == 1080
    assert initial["tracks"][0]["track_id"] == 7
    assert initial["tracks"][0]["bbox"] == [10.0, 20.0, 110.0, 220.0]
    assert initial["received_at"]


def test_ws_receives_live_frame_on_ingest(client):
    with client.websocket_connect("/api/v1/ws/tracking/CAM-001") as ws:
        frame = make_frame(frame_id=2001, tracks=[make_track(track_id=21)])
        response = client.post("/api/v1/tracking/ingest", json=frame)
        assert response.status_code == 201, response.text

        pushed = ws.receive_json()

    assert pushed["camera_id"] == "CAM-001"
    assert pushed["frame_id"] == 2001
    assert pushed["tracks"][0]["track_id"] == 21


def test_ws_receives_consecutive_live_frames(client):
    with client.websocket_connect("/api/v1/ws/tracking/CAM-001") as ws:
        for frame_id in (3001, 3002):
            response = client.post(
                "/api/v1/tracking/ingest",
                json=make_frame(frame_id=frame_id),
            )
            assert response.status_code == 201, response.text
            assert ws.receive_json()["frame_id"] == frame_id


def test_ws_broadcasts_are_isolated_per_camera(client):
    assert (
        client.post(
            "/api/v1/tracking/ingest", json=make_frame(frame_id=100)
        ).status_code
        == 201
    )

    with client.websocket_connect("/api/v1/ws/tracking/CAM-001") as ws_one:
        assert ws_one.receive_json()["frame_id"] == 100

        with client.websocket_connect("/api/v1/ws/tracking/CAM-002") as ws_two:
            assert (
                client.post(
                    "/api/v1/tracking/ingest",
                    json=make_frame(camera_id="CAM-002", frame_id=200),
                ).status_code
                == 201
            )
            assert ws_two.receive_json()["frame_id"] == 200

            assert (
                client.post(
                    "/api/v1/tracking/ingest", json=make_frame(frame_id=300)
                ).status_code
                == 201
            )
            assert ws_one.receive_json()["frame_id"] == 300


def test_ws_does_not_broadcast_out_of_order_frame(client):
    now = datetime.now(timezone.utc)
    assert (
        client.post(
            "/api/v1/tracking/ingest",
            json=make_frame(timestamp=now.isoformat(), frame_id=500),
        ).status_code
        == 201
    )

    with client.websocket_connect("/api/v1/ws/tracking/CAM-001") as ws:
        assert ws.receive_json()["frame_id"] == 500

        older = now - timedelta(seconds=60)
        assert (
            client.post(
                "/api/v1/tracking/ingest",
                json=make_frame(timestamp=older.isoformat(), frame_id=400),
            ).status_code
            == 201
        )

        newer = now + timedelta(seconds=60)
        assert (
            client.post(
                "/api/v1/tracking/ingest",
                json=make_frame(timestamp=newer.isoformat(), frame_id=600),
            ).status_code
            == 201
        )

        assert ws.receive_json()["frame_id"] == 600


def test_ws_closes_with_4404_for_unknown_camera(client):
    with client.websocket_connect("/api/v1/ws/tracking/CAM-999") as ws:
        with pytest.raises(WebSocketDisconnect) as excinfo:
            ws.receive_json()

    assert excinfo.value.code == 4404
    assert excinfo.value.reason == "unknown_camera"


def test_ws_initial_snapshot_falls_back_to_database(tmp_path):
    db_path = tmp_path / "ws-fallback.db"
    first_app = build_app(
        Settings(db_path=db_path, ingest_api_key=None, seed_demo_cameras=True)
    )
    with TestClient(first_app) as first:
        assert (
            first.post("/api/v1/tracking/ingest", json=make_frame()).status_code
            == 201
        )

    second_app = build_app(
        Settings(db_path=db_path, ingest_api_key=None, seed_demo_cameras=True)
    )
    with TestClient(second_app) as second:
        with second.websocket_connect("/api/v1/ws/tracking/CAM-001") as ws:
            initial = ws.receive_json()

    assert initial["frame_id"] == 1542
    assert initial["tracks"][0]["track_id"] == 7


class FakeSocket:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.sent: list[dict] = []

    async def accept(self) -> None:
        return None

    async def send_json(self, payload: dict) -> None:
        if self.fail:
            raise RuntimeError("socket is closed")
        self.sent.append(payload)


def test_broadcast_drops_stale_sockets_and_keeps_delivering():
    manager = TrackingConnectionManager()
    stale = FakeSocket(fail=True)
    live = FakeSocket()

    async def scenario() -> None:
        await manager.connect("CAM-001", stale)
        await manager.connect("CAM-001", live)
        await manager.broadcast("CAM-001", {"frame_id": 1})
        await manager.broadcast("CAM-001", {"frame_id": 2})

    asyncio.run(scenario())

    assert [item["frame_id"] for item in live.sent] == [1, 2]
