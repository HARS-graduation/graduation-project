from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import build_app
from app.schemas import TrackingFrameIngest

FIXTURE = Path(__file__).parent / "fixtures" / "ai_final_tracking_output.jsonl"
CAMERA_ID = "CAM-001"


def load_frames() -> list[dict]:
    lines = FIXTURE.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def parse_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


@pytest.fixture()
def client(tmp_path):
    app = build_app(
        Settings(
            db_path=tmp_path / "ai-tracking.db",
            ingest_api_key=None,
            seed_demo_cameras=True,
        )
    )
    with TestClient(app) as test_client:
        yield test_client


def test_ai_fixture_matches_the_tracking_contract():
    frames = load_frames()

    assert len(frames) >= 4
    for frame in frames:
        model = TrackingFrameIngest.model_validate(frame)
        assert model.camera_id == CAMERA_ID
        assert model.frame_width == 848
        assert model.frame_height == 464
        assert len(model.tracks) >= 2
        assert model.timestamp.utcoffset() == timedelta(0)
        for track in model.tracks:
            assert track.global_id is None
            assert isinstance(track.bbox, list)
            assert all(isinstance(value, float) for value in track.bbox)
            assert track.bbox[2] <= 848
            assert track.bbox[3] <= 464


def test_stream_ai_frames_ingests_every_frame(client):
    frames = load_frames()

    for frame in frames:
        response = client.post("/api/v1/tracking/ingest", json=frame)

        assert response.status_code == 201, response.text
        body = response.json()
        assert body["status"] == "accepted"
        assert body["camera_id"] == CAMERA_ID
        assert body["tracks_received"] == len(frame["tracks"])
        assert parse_timestamp(body["timestamp"]) == parse_timestamp(frame["timestamp"])

    assert len(frames) >= 4


def test_websocket_streams_ai_frames_in_order(client):
    frames = load_frames()

    with client.websocket_connect(f"/api/v1/ws/tracking/{CAMERA_ID}") as ws:
        for frame in frames:
            response = client.post("/api/v1/tracking/ingest", json=frame)
            assert response.status_code == 201, response.text

            pushed = ws.receive_json()

            assert pushed["camera_id"] == CAMERA_ID
            assert pushed["frame_id"] == frame["frame_id"]
            assert pushed["frame_width"] == 848
            assert pushed["frame_height"] == 464
            assert parse_timestamp(pushed["timestamp"]) == parse_timestamp(
                frame["timestamp"]
            )
            assert [track["track_id"] for track in pushed["tracks"]] == [
                track["track_id"] for track in frame["tracks"]
            ]
            assert [track["bbox"] for track in pushed["tracks"]] == [
                track["bbox"] for track in frame["tracks"]
            ]


def test_latest_returns_the_final_ai_frame(client):
    frames = load_frames()
    final = frames[-1]

    for frame in frames:
        response = client.post("/api/v1/tracking/ingest", json=frame)
        assert response.status_code == 201, response.text

    response = client.get(f"/api/v1/tracking/{CAMERA_ID}/latest")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["camera_id"] == CAMERA_ID
    assert body["frame_id"] == final["frame_id"]
    assert body["frame_width"] == 848
    assert body["frame_height"] == 464
    assert parse_timestamp(body["timestamp"]) == parse_timestamp(final["timestamp"])
    assert [track["track_id"] for track in body["tracks"]] == [
        track["track_id"] for track in final["tracks"]
    ]

    for actual, expected in zip(body["tracks"], final["tracks"]):
        assert actual["bbox"] == expected["bbox"]
        assert actual["confidence"] == pytest.approx(expected["confidence"])
        assert actual["class_name"] == expected["class_name"]
        assert actual["global_id"] is None


def test_latest_frame_is_utc_after_replay(client):
    frames = load_frames()

    for frame in frames:
        response = client.post("/api/v1/tracking/ingest", json=frame)
        assert response.status_code == 201, response.text

    body = client.get(f"/api/v1/tracking/{CAMERA_ID}/latest").json()
    stored = parse_timestamp(body["timestamp"])
    received = parse_timestamp(body["received_at"])

    assert stored.utcoffset() == timedelta(0)
    assert received.utcoffset() == timedelta(0)
    assert stored.tzinfo == timezone.utc
