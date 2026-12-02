from __future__ import annotations

import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import repository as repo
from app.config import Settings
from app.main import build_app

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import stream_ai_tracking as streamer

CAMERA_ID = "CAM-001"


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
        "camera_id": CAMERA_ID,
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
            db_path=tmp_path / "resilience.db",
            ingest_api_key=None,
            seed_demo_cameras=True,
        )
    )
    with TestClient(app) as test_client:
        yield test_client


def test_ws_ping_returns_pong(client):
    with client.websocket_connect(f"/api/v1/ws/tracking/{CAMERA_ID}") as ws:
        ws.send_text("  PiNg  ")
        reply = ws.receive_json()

    assert reply == {"type": "pong"}


def test_ws_unsupported_message_keeps_socket_open(client):
    expected_error = {
        "error": {
            "code": "unsupported_message",
            "message": (
                "Send 'ping' for heartbeat; tracking frames are server-pushed."
            ),
        }
    }

    with client.websocket_connect(f"/api/v1/ws/tracking/{CAMERA_ID}") as ws:
        ws.send_text("hello")
        assert ws.receive_json() == expected_error

        ws.send_bytes(b"ping")
        assert ws.receive_json() == expected_error

        ws.send_text("ping")
        assert ws.receive_json() == {"type": "pong"}

        response = client.post(
            "/api/v1/tracking/ingest", json=make_frame(frame_id=77)
        )
        assert response.status_code == 201, response.text
        pushed = ws.receive_json()

    assert pushed["frame_id"] == 77
    assert pushed["tracks"][0]["track_id"] == 7


def test_ws_reconnect_receives_latest_snapshot(client):
    now = datetime.now(timezone.utc)
    first = make_frame(
        timestamp=now.isoformat(),
        frame_id=101,
        tracks=[make_track(track_id=1)],
    )
    second = make_frame(
        timestamp=(now + timedelta(seconds=1)).isoformat(),
        frame_id=202,
        tracks=[make_track(track_id=2)],
    )

    assert client.post("/api/v1/tracking/ingest", json=first).status_code == 201

    with client.websocket_connect(f"/api/v1/ws/tracking/{CAMERA_ID}") as ws:
        assert ws.receive_json()["frame_id"] == 101

    assert client.post("/api/v1/tracking/ingest", json=second).status_code == 201

    with client.websocket_connect(f"/api/v1/ws/tracking/{CAMERA_ID}") as ws:
        snapshot = ws.receive_json()

    assert snapshot["frame_id"] == 202
    assert snapshot["tracks"][0]["track_id"] == 2


def test_ingest_database_error_returns_503(client, monkeypatch):
    def fail(*args, **kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(repo, "insert_tracking_frame", fail)

    response = client.post("/api/v1/tracking/ingest", json=make_frame())

    assert response.status_code == 503, response.text
    error = response.json()["error"]
    assert error["code"] == "database_unavailable"
    assert error["message"]


def test_latest_database_error_returns_503(client, monkeypatch):
    def fail(*args, **kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(repo, "get_latest_tracking_frame", fail)

    response = client.get(f"/api/v1/tracking/{CAMERA_ID}/latest")

    assert response.status_code == 503, response.text
    error = response.json()["error"]
    assert error["code"] == "database_unavailable"
    assert error["message"]


def test_streamer_retries_transient_5xx_then_accepts(monkeypatch):
    calls: list[str] = []

    def fake_http_json(method, url, payload=None, api_key=None, timeout=15.0):
        calls.append(url)
        if len(calls) < 3:
            return 503, {
                "error": {
                    "code": "database_unavailable",
                    "message": "database is locked",
                }
            }
        return 201, {"status": "accepted"}

    monkeypatch.setattr(streamer, "http_json", fake_http_json)

    status, body = streamer.request_with_retries(
        "POST",
        "http://test/api/v1/tracking/ingest",
        payload=make_frame(),
        api_key=None,
        retries=3,
        retry_backoff_ms=0,
    )

    assert status == 201
    assert body == {"status": "accepted"}
    assert len(calls) == 3


def test_streamer_retries_connection_error(monkeypatch):
    calls: list[str] = []

    def fake_http_json(method, url, payload=None, api_key=None, timeout=15.0):
        calls.append(url)
        if len(calls) == 1:
            raise streamer.ApiUnreachable("connection refused")
        return 201, {"status": "accepted"}

    monkeypatch.setattr(streamer, "http_json", fake_http_json)

    status, body = streamer.request_with_retries(
        "POST",
        "http://test/api/v1/tracking/ingest",
        payload=make_frame(),
        api_key=None,
        retries=3,
        retry_backoff_ms=0,
    )

    assert status == 201
    assert body == {"status": "accepted"}
    assert len(calls) == 2


def test_streamer_stops_after_retry_budget(monkeypatch):
    calls: list[str] = []

    def fake_http_json(method, url, payload=None, api_key=None, timeout=15.0):
        calls.append(url)
        return 503, {
            "error": {
                "code": "database_unavailable",
                "message": "database is locked",
            }
        }

    monkeypatch.setattr(streamer, "http_json", fake_http_json)

    status, body = streamer.request_with_retries(
        "POST",
        "http://test/api/v1/tracking/ingest",
        payload=make_frame(),
        api_key=None,
        retries=2,
        retry_backoff_ms=0,
    )

    assert status == 503
    assert body["error"]["code"] == "database_unavailable"
    assert len(calls) == 3


def test_stream_frames_stops_cleanly_when_api_stays_down(monkeypatch):
    calls: list[str] = []

    def fake_http_json(method, url, payload=None, api_key=None, timeout=15.0):
        calls.append(url)
        raise streamer.ApiUnreachable("connection refused")

    monkeypatch.setattr(streamer, "http_json", fake_http_json)

    stats = streamer.stream_frames(
        "http://test",
        [make_frame(frame_id=1), make_frame(frame_id=2)],
        api_key=None,
        delay_ms=0,
        retries=2,
        retry_backoff_ms=0,
    )

    assert stats.sent == 1
    assert stats.accepted == 0
    assert stats.failed == 1
    assert len(calls) == 3


def test_stream_frames_recovers_from_one_transient_failure(monkeypatch):
    calls: list[int] = []

    def fake_http_json(method, url, payload=None, api_key=None, timeout=15.0):
        calls.append(payload["frame_id"])
        if len(calls) == 1:
            return 503, {
                "error": {
                    "code": "database_unavailable",
                    "message": "database is locked",
                }
            }
        return 201, {"status": "accepted"}

    monkeypatch.setattr(streamer, "http_json", fake_http_json)

    stats = streamer.stream_frames(
        "http://test",
        [make_frame(frame_id=1), make_frame(frame_id=2)],
        api_key=None,
        delay_ms=0,
        retries=3,
        retry_backoff_ms=0,
    )

    assert stats.sent == 2
    assert stats.accepted == 2
    assert stats.failed == 0
    assert calls == [1, 1, 2]
