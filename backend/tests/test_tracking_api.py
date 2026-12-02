from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import build_app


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
            db_path=tmp_path / "tracking.db",
            ingest_api_key=None,
            seed_demo_cameras=True,
        )
    )
    with TestClient(app) as test_client:
        yield test_client


def test_ingest_tracking_frame_returns_201(client):
    payload = make_frame()

    response = client.post("/api/v1/tracking/ingest", json=payload)

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "accepted"
    assert body["camera_id"] == "CAM-001"
    assert body["tracks_received"] == 1


def test_ingest_tracking_frame_accepts_empty_tracks(client):
    response = client.post("/api/v1/tracking/ingest", json=make_frame(tracks=[]))

    assert response.status_code == 201, response.text
    assert response.json()["tracks_received"] == 0


def test_ingest_tracking_frame_optional_global_id(client):
    track = make_track()
    del track["global_id"]

    response = client.post(
        "/api/v1/tracking/ingest", json=make_frame(tracks=[track])
    )

    assert response.status_code == 201, response.text

    latest = client.get("/api/v1/tracking/CAM-001/latest")
    assert latest.status_code == 200
    assert latest.json()["tracks"][0]["global_id"] is None


def test_ingest_tracking_frame_string_and_int_track_ids(client):
    tracks = [make_track(track_id=12), make_track(track_id="trk-3")]

    response = client.post(
        "/api/v1/tracking/ingest", json=make_frame(tracks=tracks)
    )

    assert response.status_code == 201, response.text

    latest = client.get("/api/v1/tracking/CAM-001/latest").json()
    assert [item["track_id"] for item in latest["tracks"]] == [12, "trk-3"]


@pytest.mark.parametrize(
    "bbox",
    [
        [10.0, 20.0, 110.0],
        [10.0, 20.0, 110.0, 220.0, 300.0],
        [110.0, 20.0, 10.0, 220.0],
        [10.0, 220.0, 110.0, 20.0],
        [-10.0, 20.0, 110.0, 220.0],
    ],
)
def test_ingest_tracking_frame_rejects_invalid_bbox(client, bbox):
    response = client.post(
        "/api/v1/tracking/ingest",
        json=make_frame(tracks=[make_track(bbox=bbox)]),
    )

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "validation_error"


def test_ingest_tracking_frame_rejects_bbox_outside_frame(client):
    response = client.post(
        "/api/v1/tracking/ingest",
        json=make_frame(
            frame_width=100,
            frame_height=100,
            tracks=[make_track(bbox=[10.0, 20.0, 150.0, 90.0])],
        ),
    )

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "validation_error"


@pytest.mark.parametrize("confidence", [-0.1, 1.1, 2])
def test_ingest_tracking_frame_rejects_bad_confidence(client, confidence):
    response = client.post(
        "/api/v1/tracking/ingest",
        json=make_frame(tracks=[make_track(confidence=confidence)]),
    )

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "validation_error"


def test_ingest_tracking_frame_rejects_missing_required_fields(client):
    for field in ("camera_id", "timestamp"):
        payload = make_frame()
        del payload[field]
        response = client.post("/api/v1/tracking/ingest", json=payload)
        assert response.status_code == 422, f"missing {field}: {response.text}"
        assert response.json()["error"]["code"] == "validation_error"

    track = make_track()
    del track["bbox"]
    response = client.post(
        "/api/v1/tracking/ingest", json=make_frame(tracks=[track])
    )
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "validation_error"


def test_ingest_tracking_frame_rejects_naive_timestamp(client):
    naive = datetime.now().replace(tzinfo=None).isoformat()

    response = client.post(
        "/api/v1/tracking/ingest", json=make_frame(timestamp=naive)
    )

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "validation_error"


def test_ingest_tracking_frame_rejects_malformed_timestamp(client):
    response = client.post(
        "/api/v1/tracking/ingest", json=make_frame(timestamp="yesterday noon")
    )

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "validation_error"


def test_ingest_tracking_frame_normalises_timestamp_to_utc(client):
    payload = make_frame(timestamp="2026-10-27T17:32:10.123+03:00")

    response = client.post("/api/v1/tracking/ingest", json=payload)

    assert response.status_code == 201, response.text
    returned = datetime.fromisoformat(response.json()["timestamp"])
    assert returned.utcoffset() == timedelta(0)
    assert returned == datetime(
        2026, 10, 27, 14, 32, 10, 123000, tzinfo=timezone.utc
    )

    latest = client.get("/api/v1/tracking/CAM-001/latest").json()
    stored = datetime.fromisoformat(latest["timestamp"])
    assert stored.utcoffset() == timedelta(0)
    assert stored == returned


def test_ingest_tracking_frame_unknown_camera_returns_404(client):
    response = client.post(
        "/api/v1/tracking/ingest", json=make_frame(camera_id="CAM-999")
    )

    assert response.status_code == 404, response.text
    error = response.json()["error"]
    assert error["code"] == "unknown_camera"
    assert error["details"] == {"camera_id": "CAM-999"}


def test_ingest_tracking_frame_requires_api_key_when_configured(tmp_path):
    app = build_app(
        Settings(
            db_path=tmp_path / "secured-tracking.db",
            ingest_api_key="secret-key",
            seed_demo_cameras=True,
        )
    )
    with TestClient(app) as secured:
        missing = secured.post("/api/v1/tracking/ingest", json=make_frame())
        assert missing.status_code == 401
        assert missing.json()["error"]["code"] == "invalid_api_key"

        wrong = secured.post(
            "/api/v1/tracking/ingest",
            json=make_frame(),
            headers={"X-API-Key": "wrong"},
        )
        assert wrong.status_code == 401

        accepted = secured.post(
            "/api/v1/tracking/ingest",
            json=make_frame(),
            headers={"X-API-Key": "secret-key"},
        )
        assert accepted.status_code == 201, accepted.text


def test_latest_tracking_frame_returns_stored_frame(client):
    payload = make_frame()
    client.post("/api/v1/tracking/ingest", json=payload)

    response = client.get("/api/v1/tracking/CAM-001/latest")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["camera_id"] == "CAM-001"
    assert body["frame_id"] == 1542
    assert body["frame_width"] == 1920
    assert body["frame_height"] == 1080
    assert len(body["tracks"]) == 1
    track = body["tracks"][0]
    assert track["track_id"] == 7
    assert track["global_id"] == "GID-0001"
    assert track["bbox"] == [10.0, 20.0, 110.0, 220.0]
    assert track["confidence"] == pytest.approx(0.92)
    assert track["class_name"] == "person"


def test_latest_tracking_frame_newest_wins(client):
    older = datetime.now(timezone.utc) - timedelta(minutes=5)
    newest = datetime.now(timezone.utc)

    client.post(
        "/api/v1/tracking/ingest",
        json=make_frame(timestamp=newest.isoformat(), frame_id=200, tracks=[]),
    )
    client.post(
        "/api/v1/tracking/ingest",
        json=make_frame(timestamp=older.isoformat(), frame_id=100),
    )

    latest = client.get("/api/v1/tracking/CAM-001/latest").json()
    assert latest["frame_id"] == 200
    assert latest["tracks"] == []


def test_latest_tracking_frame_before_any_frame_returns_404(client):
    response = client.get("/api/v1/tracking/CAM-002/latest")

    assert response.status_code == 404, response.text
    error = response.json()["error"]
    assert error["code"] == "tracking_not_found"
    assert error["details"] == {"camera_id": "CAM-002"}


def test_latest_tracking_frame_unknown_camera_returns_404(client):
    response = client.get("/api/v1/tracking/CAM-999/latest")

    assert response.status_code == 404, response.text
    error = response.json()["error"]
    assert error["code"] == "unknown_camera"
    assert error["details"] == {"camera_id": "CAM-999"}


def test_latest_tracking_frame_falls_back_to_database(tmp_path):
    db_path = tmp_path / "fallback.db"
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
        response = second.get("/api/v1/tracking/CAM-001/latest")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["frame_id"] == 1542
    assert body["tracks"][0]["track_id"] == 7


def test_tracking_openapi_documents_422(client):
    schema = client.get("/openapi.json").json()

    tracking = schema["paths"]["/api/v1/tracking/ingest"]["post"]["responses"]
    assert "422" in tracking
    assert "201" in tracking

    alerts = schema["paths"]["/api/v1/alerts"]["post"]["responses"]
    assert "422" not in alerts
