from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from fastapi import WebSocketDisconnect
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator

from app.config import Settings
from app.main import build_app
from app.realtime import FightConnectionManager, FIGHT_UNSUPPORTED_MESSAGE

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads(
    (ROOT / "api" / "fight.schema.json").read_text(encoding="utf-8")
)
ENVELOPE_VALIDATOR = Draft202012Validator(
    {"$ref": "#/$defs/FightAlertEnvelope", "$defs": SCHEMA["$defs"]}
)

BASE_PATH = "/api/v1/fights"
INGEST_URL = f"{BASE_PATH}/ingest"
GLOBAL_WS = "/api/v1/ws/fights"
CAMERA_WS = "/api/v1/ws/fights/{camera_id}"


def make_event(
    event_id: str,
    *,
    camera_id: str = "CAM-001",
    timestamp: str = "2026-12-12T00:15:00Z",
    status: str = "active",
    severity: str = "high",
    confidence: float = 0.94,
) -> dict:
    return {
        "schema_version": "1.0",
        "event_id": event_id,
        "camera_id": camera_id,
        "timestamp": timestamp,
        "start_time": "2026-12-12T00:14:52Z",
        "end_time": "2026-12-12T00:15:08Z",
        "frame_id": 18432,
        "confidence": confidence,
        "severity": severity,
        "status": status,
        "involved_track_ids": [7, 12],
        "bounding_boxes": [
            {
                "x1": 412.5,
                "y1": 188.0,
                "x2": 530.0,
                "y2": 702.0,
                "track_id": 7,
                "confidence": 0.93,
            }
        ],
        "clip_url": (
            "s3://surveillance-alerts/2026/12/12/CAM-001/"
            f"{event_id}.mp4"
        ),
        "snapshot_url": None,
        "metadata": {
            "model_name": "fight-lstm-v2",
            "fps": 25,
            "duration_sec": 16,
        },
    }


@pytest.fixture()
def client(tmp_path):
    app = build_app(
        Settings(
            db_path=tmp_path / "fight-ws.db",
            ingest_api_key=None,
            seed_demo_cameras=True,
        )
    )
    with TestClient(app) as test_client:
        yield test_client


def assert_envelope(payload: dict, alert_type: str) -> None:
    assert list(ENVELOPE_VALIDATOR.iter_errors(payload)) == []
    assert payload["type"] == alert_type
    assert payload["timestamp"]


def ingest(client: TestClient, event: dict, expected: int = 201) -> dict:
    response = client.post(INGEST_URL, json=event)
    assert response.status_code == expected, response.text
    return response.json()


def test_global_websocket_receives_fight_alert(client):
    with client.websocket_connect(GLOBAL_WS) as ws:
        ingest(client, make_event("fight-ws-global"))
        envelope = ws.receive_json()

    assert_envelope(envelope, "fight_alert")
    assert envelope["event"]["event_id"] == "fight-ws-global"
    assert envelope["event"]["camera_id"] == "CAM-001"
    assert envelope["event"]["status"] == "active"


def test_camera_websocket_receives_fight_alert(client):
    with client.websocket_connect(CAMERA_WS.format(camera_id="CAM-001")) as ws:
        ingest(client, make_event("fight-ws-camera"))
        envelope = ws.receive_json()

    assert_envelope(envelope, "fight_alert")
    assert envelope["event"]["event_id"] == "fight-ws-camera"
    assert envelope["event"]["camera_id"] == "CAM-001"


def test_global_and_camera_subscribers_both_receive(client):
    with (
        client.websocket_connect(GLOBAL_WS) as global_ws,
        client.websocket_connect(CAMERA_WS.format(camera_id="CAM-001")) as cam_ws,
    ):
        ingest(client, make_event("fight-ws-both"))
        global_envelope = global_ws.receive_json()
        cam_envelope = cam_ws.receive_json()

    assert_envelope(global_envelope, "fight_alert")
    assert_envelope(cam_envelope, "fight_alert")
    assert global_envelope["event"]["event_id"] == "fight-ws-both"
    assert cam_envelope["event"]["event_id"] == "fight-ws-both"


def test_camera_websocket_isolation(client):
    with (
        client.websocket_connect(GLOBAL_WS) as global_ws,
        client.websocket_connect(CAMERA_WS.format(camera_id="CAM-001")) as cam_one,
        client.websocket_connect(CAMERA_WS.format(camera_id="CAM-002")) as cam_two,
    ):
        ingest(client, make_event("fight-ws-cam2", camera_id="CAM-002"))

        global_two = global_ws.receive_json()
        camera_two = cam_two.receive_json()

        ingest(client, make_event("fight-ws-cam1", camera_id="CAM-001"))

        camera_one = cam_one.receive_json()
        global_one = global_ws.receive_json()

    assert_envelope(global_two, "fight_alert")
    assert_envelope(camera_two, "fight_alert")
    assert global_two["event"]["event_id"] == "fight-ws-cam2"
    assert camera_two["event"]["event_id"] == "fight-ws-cam2"

    assert_envelope(camera_one, "fight_alert")
    assert camera_one["event"]["event_id"] == "fight-ws-cam1"
    assert camera_one["event"]["camera_id"] == "CAM-001"
    assert global_one["event"]["event_id"] == "fight-ws-cam1"


def test_duplicate_ingest_does_not_rebroadcast(client):
    event = make_event("fight-ws-duplicate")
    second = make_event(
        "fight-ws-after-duplicate",
        timestamp="2026-12-12T00:20:00Z",
    )

    with client.websocket_connect(GLOBAL_WS) as ws:
        ingest(client, event)
        first = ws.receive_json()

        duplicate = ingest(client, event, expected=200)
        assert duplicate["duplicate"] is True

        ingest(client, second)
        next_envelope = ws.receive_json()

    assert first["event"]["event_id"] == "fight-ws-duplicate"
    assert next_envelope["event"]["event_id"] == "fight-ws-after-duplicate"


def test_review_broadcasts_fight_update_to_all_subscribers(client):
    event = make_event("fight-ws-review")

    with (
        client.websocket_connect(GLOBAL_WS) as global_ws,
        client.websocket_connect(CAMERA_WS.format(camera_id="CAM-001")) as cam_ws,
    ):
        ingest(client, event)
        assert global_ws.receive_json()["type"] == "fight_alert"
        assert cam_ws.receive_json()["type"] == "fight_alert"

        response = client.patch(
            f"{BASE_PATH}/fight-ws-review",
            json={"status": "confirmed", "note": "operator reviewed"},
            headers={"X-User-Id": "operator-9"},
        )
        assert response.status_code == 200, response.text

        global_update = global_ws.receive_json()
        cam_update = cam_ws.receive_json()

    assert_envelope(global_update, "fight_update")
    assert_envelope(cam_update, "fight_update")
    for update in (global_update, cam_update):
        assert update["event"]["event_id"] == "fight-ws-review"
        assert update["event"]["status"] == "confirmed"
        assert update["event"]["reviewed_by"] == "operator-9"
        assert update["event"]["reviewed_at"]


def test_camera_websocket_unknown_camera_closes_4404(client):
    with client.websocket_connect(CAMERA_WS.format(camera_id="CAM-UNKNOWN")) as ws:
        with pytest.raises(WebSocketDisconnect) as excinfo:
            ws.receive_json()

    assert excinfo.value.code == 4404
    assert excinfo.value.reason == "unknown_camera"


@pytest.mark.parametrize("path", [GLOBAL_WS, CAMERA_WS.format(camera_id="CAM-001")])
def test_websocket_heartbeat_and_unsupported_messages(client, path):
    with client.websocket_connect(path) as ws:
        ws.send_text("  PiNg  ")
        assert ws.receive_json() == {"type": "pong"}

        ws.send_text("hello")
        assert ws.receive_json() == FIGHT_UNSUPPORTED_MESSAGE

        ws.send_bytes(b"ping")
        assert ws.receive_json() == FIGHT_UNSUPPORTED_MESSAGE

        ws.send_text("ping")
        assert ws.receive_json() == {"type": "pong"}

        ingest(client, make_event(f"fight-ws-heartbeat-{path.count('/')}"))
        envelope = ws.receive_json()

    assert_envelope(envelope, "fight_alert")


def test_abrupt_disconnect_does_not_break_remaining_subscribers(client):
    with client.websocket_connect(GLOBAL_WS) as survivor:
        with client.websocket_connect(GLOBAL_WS) as leaving:
            leaving.close()

        ingest(client, make_event("fight-ws-after-close"))
        envelope = survivor.receive_json()

    assert_envelope(envelope, "fight_alert")
    assert envelope["event"]["event_id"] == "fight-ws-after-close"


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


def test_manager_drops_stale_socket_and_keeps_delivering():
    manager = FightConnectionManager()
    stale_global = FakeSocket(fail=True)
    stale_camera = FakeSocket(fail=True)
    live_global = FakeSocket()
    live_camera = FakeSocket()

    async def scenario() -> None:
        await manager.connect_global(stale_global)
        await manager.connect_global(live_global)
        await manager.connect_camera("CAM-001", stale_camera)
        await manager.connect_camera("CAM-001", live_camera)
        await manager.broadcast("CAM-001", {"type": "fight_alert", "n": 1})
        await manager.broadcast("CAM-001", {"type": "fight_alert", "n": 2})
        await manager.broadcast("CAM-002", {"type": "fight_alert", "n": 3})

    asyncio.run(scenario())

    assert [item["n"] for item in live_global.sent] == [1, 2, 3]
    assert [item["n"] for item in live_camera.sent] == [1, 2]


def test_broadcast_failure_does_not_fail_ingest(client):
    async def fail(camera_id: str, payload: dict) -> None:
        raise RuntimeError("broadcast is broken")

    client.app.state.fight_manager.broadcast = fail

    response = client.post(INGEST_URL, json=make_event("fight-ws-broken-fanout"))

    assert response.status_code == 201, response.text
    assert response.json()["duplicate"] is False
