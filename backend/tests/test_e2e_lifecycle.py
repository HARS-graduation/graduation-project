from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import WebSocketDisconnect
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import build_app

CAMERA_ONE = "CAM-001"
CAMERA_TWO = "CAM-002"
INGEST_KEY = "e2e-secret"


def iso(offset_seconds: int = 0) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=offset_seconds)).isoformat()


def make_track(**overrides):
    track = {
        "track_id": 1,
        "global_id": None,
        "bbox": [10.0, 20.0, 110.0, 220.0],
        "confidence": 0.9,
        "class_name": "person",
    }
    track.update(overrides)
    return track


def make_frame(
    camera_id: str = CAMERA_ONE,
    frame_id: int = 1,
    tracks: list[dict] | None = None,
    timestamp: str | None = None,
):
    return {
        "camera_id": camera_id,
        "timestamp": timestamp or iso(frame_id),
        "frame_id": frame_id,
        "frame_width": 1920,
        "frame_height": 1080,
        "tracks": tracks if tracks is not None else [make_track()],
    }


def make_camera(camera_id: str = "CAM-010", **overrides):
    camera = {
        "camera_id": camera_id,
        "name": "E2E Camera",
        "zone": "Test Zone",
        "latitude": 30.05,
        "longitude": 31.27,
        "stream_path": f"stream-{camera_id.lower()}",
        "fps_target": 25.0,
        "is_active": True,
    }
    camera.update(overrides)
    return camera


def make_alert(camera_id: str = CAMERA_ONE, **overrides):
    alert = {
        "event_id": str(uuid.uuid4()),
        "event_type": "fight",
        "camera_id": camera_id,
        "timestamp": iso(),
        "confidence": 0.88,
        "track_id": "trk-1",
        "reason": "e2e lifecycle",
    }
    alert.update(overrides)
    return alert


def auth_headers():
    return {"X-API-Key": INGEST_KEY}


def post_frame(client: TestClient, frame: dict):
    return client.post(
        "/api/v1/tracking/ingest", json=frame, headers=auth_headers()
    )


@pytest.fixture()
def client(tmp_path):
    app = build_app(
        Settings(
            db_path=tmp_path / "e2e.db",
            ingest_api_key=INGEST_KEY,
            seed_demo_cameras=True,
        )
    )
    with TestClient(app) as test_client:
        yield test_client


def test_camera_registration_and_retrieval(client):
    seeded = client.get("/api/v1/cameras")
    assert seeded.status_code == 200
    seeded_ids = {camera["camera_id"] for camera in seeded.json()}
    assert {CAMERA_ONE, CAMERA_TWO} <= seeded_ids

    payload = make_camera()
    created = client.post("/api/v1/cameras", json=payload)
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["camera_id"] == payload["camera_id"]
    assert body["name"] == payload["name"]
    assert body["zone"] == payload["zone"]
    assert body["stream_path"] == payload["stream_path"]
    assert body["status"] == "unknown"
    assert body["is_active"] is True

    fetched = client.get(f"/api/v1/cameras/{payload['camera_id']}")
    assert fetched.status_code == 200, fetched.text
    assert fetched.json() == body

    listed_ids = {
        camera["camera_id"] for camera in client.get("/api/v1/cameras").json()
    }
    assert payload["camera_id"] in listed_ids

    duplicate = client.post("/api/v1/cameras", json=payload)
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "camera_already_exists"

    missing = client.get("/api/v1/cameras/CAM-999")
    assert missing.status_code == 404
    error = missing.json()["error"]
    assert error["code"] == "camera_not_found"
    assert error["details"] == {"camera_id": "CAM-999"}


def test_authenticated_ingest_and_http_error_envelopes(client):
    frame = make_frame()

    missing = client.post("/api/v1/tracking/ingest", json=frame)
    assert missing.status_code == 401
    assert missing.json()["error"]["code"] == "invalid_api_key"

    wrong = client.post(
        "/api/v1/tracking/ingest",
        json=frame,
        headers={"X-API-Key": "not-the-key"},
    )
    assert wrong.status_code == 401
    assert wrong.json()["error"]["code"] == "invalid_api_key"

    invalid = post_frame(
        client,
        make_frame(tracks=[make_track(confidence=1.5)]),
    )
    assert invalid.status_code == 422
    error = invalid.json()["error"]
    assert error["code"] == "validation_error"
    assert error["details"]
    assert all(detail["field"] for detail in error["details"])

    accepted = post_frame(client, frame)
    assert accepted.status_code == 201, accepted.text
    body = accepted.json()
    assert body["status"] == "accepted"
    assert body["camera_id"] == CAMERA_ONE
    assert body["tracks_received"] == 1

    unknown = post_frame(client, make_frame(camera_id="CAM-999"))
    assert unknown.status_code == 404
    assert unknown.json()["error"]["code"] == "unknown_camera"


def test_websocket_snapshot_live_heartbeat_and_multi_camera_isolation(client):
    first = make_frame(
        camera_id=CAMERA_ONE, frame_id=1, tracks=[make_track(track_id=11)]
    )
    second = make_frame(
        camera_id=CAMERA_ONE, frame_id=2, tracks=[make_track(track_id=12)]
    )
    other_first = make_frame(
        camera_id=CAMERA_TWO, frame_id=101, tracks=[make_track(track_id=21)]
    )
    other_second = make_frame(
        camera_id=CAMERA_TWO, frame_id=102, tracks=[make_track(track_id=22)]
    )

    assert post_frame(client, first).status_code == 201
    assert post_frame(client, other_first).status_code == 201

    with client.websocket_connect(
        f"/api/v1/ws/tracking/{CAMERA_ONE}"
    ) as one:
        snapshot = one.receive_json()
        assert snapshot["camera_id"] == CAMERA_ONE
        assert snapshot["frame_id"] == 1
        assert snapshot["tracks"][0]["track_id"] == 11

        with client.websocket_connect(
            f"/api/v1/ws/tracking/{CAMERA_TWO}"
        ) as two:
            other_snapshot = two.receive_json()
            assert other_snapshot["camera_id"] == CAMERA_TWO
            assert other_snapshot["frame_id"] == 101
            assert other_snapshot["tracks"][0]["track_id"] == 21

            one.send_text("  PiNg  ")
            assert one.receive_json() == {"type": "pong"}

            one.send_text("unexpected")
            assert one.receive_json() == {
                "error": {
                    "code": "unsupported_message",
                    "message": (
                        "Send 'ping' for heartbeat; "
                        "tracking frames are server-pushed."
                    ),
                }
            }

            assert post_frame(client, second).status_code == 201
            live_one = one.receive_json()
            assert live_one["frame_id"] == 2
            assert live_one["tracks"][0]["track_id"] == 12

            assert post_frame(client, other_second).status_code == 201
            live_two = two.receive_json()
            assert live_two["frame_id"] == 102
            assert live_two["tracks"][0]["track_id"] == 22


def test_websocket_closes_with_4404_for_unknown_camera(client):
    with client.websocket_connect("/api/v1/ws/tracking/CAM-999") as ws:
        with pytest.raises(WebSocketDisconnect) as excinfo:
            ws.receive_json()

    assert excinfo.value.code == 4404
    assert excinfo.value.reason == "unknown_camera"


def test_latest_state_matches_ingested_frames_per_camera(client):
    one_first = make_frame(
        camera_id=CAMERA_ONE,
        frame_id=10,
        tracks=[make_track(track_id=1)],
        timestamp=iso(1),
    )
    one_last = make_frame(
        camera_id=CAMERA_ONE,
        frame_id=11,
        tracks=[make_track(track_id=2)],
        timestamp=iso(2),
    )
    two_last = make_frame(
        camera_id=CAMERA_TWO,
        frame_id=20,
        tracks=[make_track(track_id=3)],
        timestamp=iso(2),
    )

    for frame in (one_first, one_last, two_last):
        assert post_frame(client, frame).status_code == 201

    latest_one = client.get(f"/api/v1/tracking/{CAMERA_ONE}/latest")
    latest_two = client.get(f"/api/v1/tracking/{CAMERA_TWO}/latest")

    assert latest_one.status_code == 200, latest_one.text
    assert latest_two.status_code == 200, latest_two.text

    one_body = latest_one.json()
    two_body = latest_two.json()
    assert one_body["camera_id"] == CAMERA_ONE
    assert one_body["frame_id"] == 11
    assert one_body["tracks"][0]["track_id"] == 2
    assert two_body["camera_id"] == CAMERA_TWO
    assert two_body["frame_id"] == 20
    assert two_body["tracks"][0]["track_id"] == 3

    no_frames = client.get("/api/v1/tracking/CAM-003/latest")
    assert no_frames.status_code == 404
    assert no_frames.json()["error"]["code"] == "tracking_not_found"

    unknown = client.get("/api/v1/tracking/CAM-999/latest")
    assert unknown.status_code == 404
    assert unknown.json()["error"]["code"] == "unknown_camera"


def test_latest_state_survives_an_app_restart(tmp_path):
    db_path = tmp_path / "e2e-restart.db"
    frame = make_frame(frame_id=77, tracks=[make_track(track_id=5)])

    first_app = build_app(
        Settings(
            db_path=db_path,
            ingest_api_key=INGEST_KEY,
            seed_demo_cameras=True,
        )
    )
    with TestClient(first_app) as first:
        assert post_frame(first, frame).status_code == 201

    second_app = build_app(
        Settings(
            db_path=db_path,
            ingest_api_key=INGEST_KEY,
            seed_demo_cameras=True,
        )
    )
    with TestClient(second_app) as second:
        latest = second.get(f"/api/v1/tracking/{CAMERA_ONE}/latest")
        assert latest.status_code == 200
        assert latest.json()["frame_id"] == 77
        assert latest.json()["tracks"][0]["track_id"] == 5

        with second.websocket_connect(
            f"/api/v1/ws/tracking/{CAMERA_ONE}"
        ) as ws:
            snapshot = ws.receive_json()
        assert snapshot["frame_id"] == 77


def test_alert_lifecycle_with_active_cameras(client):
    payload = make_alert(camera_id=CAMERA_TWO)

    created = client.post(
        "/api/v1/alerts", json=payload, headers=auth_headers()
    )
    assert created.status_code == 201, created.text
    assert created.json()["status"] == "new"
    assert created.json()["duplicate"] is False

    duplicate = client.post(
        "/api/v1/alerts", json=payload, headers=auth_headers()
    )
    assert duplicate.status_code == 200
    assert duplicate.json()["duplicate"] is True

    listed = client.get("/api/v1/alerts")
    assert listed.status_code == 200
    page = listed.json()
    assert page["total"] == 1
    item = page["items"][0]
    assert item["event_id"] == payload["event_id"]
    assert item["camera_id"] == CAMERA_TWO
    assert item["camera_name"] == "Main Corridor"
    assert item["zone"] == "Building A"

    filtered = client.get(
        "/api/v1/alerts",
        params={"camera_id": CAMERA_TWO, "status": "new"},
    )
    assert filtered.json()["total"] == 1

    decided = client.patch(
        f"/api/v1/alerts/{payload['event_id']}/status",
        json={"status": "confirmed", "note": "reviewed in e2e"},
        headers={"X-User-Id": "operator-e2e"},
    )
    assert decided.status_code == 200, decided.text
    decided_body = decided.json()
    assert decided_body["status"] == "confirmed"
    assert decided_body["status_by"] == "operator-e2e"
    assert decided_body["status_at"] is not None

    reread = client.get(f"/api/v1/alerts/{payload['event_id']}")
    assert reread.status_code == 200
    assert reread.json()["status"] == "confirmed"

    repeated = client.patch(
        f"/api/v1/alerts/{payload['event_id']}/status",
        json={"status": "dismissed"},
    )
    assert repeated.status_code == 409
    assert repeated.json()["error"]["code"] == "invalid_status_transition"

    unknown = client.post(
        "/api/v1/alerts",
        json=make_alert(camera_id="CAM-999"),
        headers=auth_headers(),
    )
    assert unknown.status_code == 400
    assert unknown.json()["error"]["code"] == "unknown_camera"
