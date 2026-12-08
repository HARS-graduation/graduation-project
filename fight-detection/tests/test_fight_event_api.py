"""F6.3 - Fight event API and frontend contract checks.

These tests run the real FastAPI app in-process. They prove what the current
backend does, and mark the F3.1/F4.1 gaps as strict xfails so the suite stays
green while the dependency is still open.
"""

from __future__ import annotations

import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

from app.config import Settings  # noqa: E402
from app.main import build_app  # noqa: E402


def make_payload(**overrides):
    payload = {
        "event_id": str(uuid.uuid4()),
        "event_type": "fight",
        "camera_id": "CAM-002",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "confidence": 0.91,
        "track_id": "T-201",
        "global_id": "GID-4201",
        "clip_uri": "s3://alerts/2026/12/08/fight.mp4",
        "reason": "two persons, high motion for 2.4 s",
    }
    payload.update(overrides)
    return payload


@pytest.fixture()
def client(tmp_path):
    app = build_app(
        Settings(
            db_path=tmp_path / "alerts.db",
            ingest_api_key=None,
            seed_demo_cameras=True,
        )
    )
    with TestClient(app) as test_client:
        yield test_client


def create(client, **overrides):
    return client.post("/api/v1/alerts", json=make_payload(**overrides))


def test_fight_event_round_trip(client):
    payload = make_payload()
    response = create(client, event_id=payload["event_id"])
    assert response.status_code == 201, response.text
    accepted = response.json()
    assert accepted["duplicate"] is False
    assert accepted["status"] == "new"

    alert = client.get(f"/api/v1/alerts/{payload['event_id']}").json()
    assert alert["event_type"] == "fight"
    assert alert["camera_id"] == "CAM-002"
    assert alert["camera_name"] == "Main Corridor"
    assert alert["zone"] == "Building A"
    assert alert["confidence"] == pytest.approx(0.91)
    assert alert["track_id"] == "T-201"
    assert alert["global_id"] == "GID-4201"
    assert alert["status"] == "new"


def test_duplicate_event_id_is_idempotent(client):
    payload = make_payload()
    assert create(client, event_id=payload["event_id"]).status_code == 201
    duplicate = create(client, event_id=payload["event_id"])
    assert duplicate.status_code == 200
    assert duplicate.json()["duplicate"] is True
    assert client.get("/api/v1/alerts").json()["total"] == 1


def test_unknown_camera_is_rejected(client):
    response = create(client, camera_id="CAM-999")
    assert response.status_code == 400
    body = response.json()
    assert body["error"]["code"] == "unknown_camera"
    assert body["error"]["details"]["camera_id"] == "CAM-999"


def test_validation_errors_are_structured(client):
    response = create(client, confidence=1.4, timestamp="not-a-date")
    assert response.status_code == 400
    body = response.json()
    assert body["error"]["code"] == "validation_error"
    fields = {item["field"] for item in body["error"]["details"]}
    assert "confidence" in fields
    assert "timestamp" in fields


def test_missing_event_id_is_rejected(client):
    payload = make_payload()
    payload.pop("event_id")
    response = client.post("/api/v1/alerts", json=payload)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "validation_error"


def test_timestamp_more_than_five_minutes_ahead_is_rejected(client):
    future = (datetime.now(timezone.utc) + timedelta(minutes=6)).isoformat()
    response = create(client, timestamp=future)
    assert response.status_code == 400
    assert "timestamp" in response.text


def test_timestamp_is_normalised_to_utc(client):
    payload = make_payload(timestamp="2026-01-08T12:15:02+02:00")
    response = create(client, event_id=payload["event_id"], timestamp=payload["timestamp"])
    assert response.status_code == 201
    alert = client.get(f"/api/v1/alerts/{payload['event_id']}").json()
    assert alert["timestamp"].startswith("2026-01-08T10:15:02")


def test_list_filters_by_event_type_and_confidence(client):
    create(client, confidence=0.9)
    create(client, confidence=0.5)
    create(client, event_type="smoking")

    fights = client.get("/api/v1/alerts", params={"event_type": "fight"}).json()
    assert fights["total"] == 2
    assert all(item["event_type"] == "fight" for item in fights["items"])

    strong = client.get(
        "/api/v1/alerts", params={"event_type": "fight", "min_confidence": 0.8}
    ).json()
    assert strong["total"] == 1
    assert strong["items"][0]["confidence"] == pytest.approx(0.9)


def test_list_filters_by_status_and_camera(client):
    first = make_payload()
    create(client, event_id=first["event_id"])
    create(client, camera_id="CAM-003")
    client.patch(
        f"/api/v1/alerts/{first['event_id']}/status", json={"status": "confirmed"}
    )

    confirmed = client.get("/api/v1/alerts", params={"status": "confirmed"}).json()
    assert confirmed["total"] == 1
    assert confirmed["items"][0]["event_id"] == first["event_id"]

    cam3 = client.get("/api/v1/alerts", params={"camera_id": "CAM-003"}).json()
    assert cam3["total"] == 1
    assert cam3["items"][0]["camera_id"] == "CAM-003"


def test_list_paginates_and_sorts_newest_first(client):
    now = datetime.now(timezone.utc)
    ids = []
    for index in range(5):
        payload = make_payload(
            timestamp=(now - timedelta(minutes=index)).isoformat(),
            confidence=0.5 + index / 20,
        )
        ids.append(payload["event_id"])
        create(client, event_id=payload["event_id"], timestamp=payload["timestamp"])

    page = client.get("/api/v1/alerts", params={"limit": 2, "offset": 0}).json()
    assert page["total"] == 5
    assert page["limit"] == 2
    assert len(page["items"]) == 2
    stamps = [item["timestamp"] for item in page["items"]]
    assert stamps == sorted(stamps, reverse=True)


def test_status_transition_is_one_way(client):
    payload = make_payload()
    create(client, event_id=payload["event_id"])

    confirmed = client.patch(
        f"/api/v1/alerts/{payload['event_id']}/status",
        json={"status": "confirmed"},
        headers={"X-User-Id": "M. Ezzat"},
    )
    assert confirmed.status_code == 200
    assert confirmed.json()["status"] == "confirmed"
    assert confirmed.json()["status_by"] == "M. Ezzat"

    again = client.patch(
        f"/api/v1/alerts/{payload['event_id']}/status",
        json={"status": "dismissed"},
    )
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "invalid_status_transition"


def test_unknown_alert_is_404(client):
    missing = "00000000-0000-4000-8000-000000000000"
    assert client.get(f"/api/v1/alerts/{missing}").status_code == 404
    assert (
        client.patch(
            f"/api/v1/alerts/{missing}/status", json={"status": "confirmed"}
        ).status_code
        == 404
    )


def test_cors_allows_the_console_origin(client):
    response = client.options(
        "/api/v1/alerts",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_ingest_key_can_be_enforced(tmp_path):
    app = build_app(
        Settings(
            db_path=tmp_path / "keyed.db",
            ingest_api_key="secret-key",
            seed_demo_cameras=True,
        )
    )
    with TestClient(app) as keyed:
        assert keyed.post("/api/v1/alerts", json=make_payload()).status_code == 401
        ok = keyed.post(
            "/api/v1/alerts",
            json=make_payload(),
            headers={"X-API-Key": "secret-key"},
        )
        assert ok.status_code == 201


@pytest.mark.xfail(
    strict=True,
    reason="F3.1/F4.1 gap: AlertCreate forbids involved track_ids, so multi-person fights cannot be stored.",
)
def test_fight_event_accepts_involved_track_ids(client):
    payload = make_payload(track_ids=["T-201", "T-202"])
    response = client.post("/api/v1/alerts", json=payload)
    assert response.status_code == 201, response.text
    alert = client.get(f"/api/v1/alerts/{payload['event_id']}").json()
    assert alert["track_ids"] == ["T-201", "T-202"]


@pytest.mark.xfail(
    strict=True,
    reason="F3.1/F4.1 gap: the fight schema calls the score 'score' but the API field is 'confidence'.",
)
def test_fight_event_accepts_score_alias(client):
    payload = make_payload()
    payload.pop("confidence")
    payload["score"] = 0.93
    response = client.post("/api/v1/alerts", json=payload)
    assert response.status_code == 201, response.text
    assert response.json()["status"] == "new"
