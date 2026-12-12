from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import build_app

BASE_PATH = "/api/v1/fights"
INGEST_URL = f"{BASE_PATH}/ingest"


def make_event(
    event_id: str,
    *,
    camera_id: str = "CAM-001",
    timestamp: str = "2026-12-12T00:15:00Z",
    status: str = "active",
    severity: str = "medium",
    confidence: float = 0.8,
    **overrides,
) -> dict:
    event = {
        "schema_version": "1.0",
        "event_id": event_id,
        "camera_id": camera_id,
        "timestamp": timestamp,
        "confidence": confidence,
        "severity": severity,
        "status": status,
        "involved_track_ids": [7],
        "bounding_boxes": [
            {
                "x1": 10.0,
                "y1": 20.0,
                "x2": 110.0,
                "y2": 220.0,
                "track_id": 7,
                "confidence": 0.9,
            }
        ],
        "metadata": {"model_name": "fight-lstm-v2", "fps": 25},
    }
    event.update(overrides)
    return event


STANDARD_EVENTS = [
    make_event(
        "fight-e1",
        camera_id="CAM-001",
        timestamp="2026-12-12T00:15:00Z",
        status="active",
        severity="high",
        confidence=0.95,
    ),
    make_event(
        "fight-e2",
        camera_id="CAM-001",
        timestamp="2026-12-12T01:15:00Z",
        status="confirmed",
        severity="medium",
        confidence=0.75,
    ),
    make_event(
        "fight-e3",
        camera_id="CAM-002",
        timestamp="2026-12-11T23:15:00Z",
        status="active",
        severity="low",
        confidence=0.45,
    ),
    make_event(
        "fight-e4",
        camera_id="CAM-002",
        timestamp="2026-12-12T02:15:00Z",
        status="dismissed",
        severity="critical",
        confidence=0.99,
    ),
    make_event(
        "fight-e5",
        camera_id="CAM-003",
        timestamp="2026-12-12T03:15:00Z",
        status="resolved",
        severity="high",
        confidence=0.65,
    ),
]


@pytest.fixture()
def env(tmp_path):
    db_path = tmp_path / "fight-history.db"
    app = build_app(
        Settings(
            db_path=db_path,
            ingest_api_key=None,
            seed_demo_cameras=True,
        )
    )
    with TestClient(app) as client:
        yield client, db_path


@pytest.fixture()
def client(env):
    return env[0]


def seed(client: TestClient, events: list[dict]) -> None:
    for event in events:
        response = client.post(INGEST_URL, json=event)
        assert response.status_code == 201, response.text


def ids(response) -> list[str]:
    return [item["event_id"] for item in response.json()["items"]]


def test_list_without_filters_returns_everything_newest_first(client):
    seed(client, list(reversed(STANDARD_EVENTS)))

    response = client.get(BASE_PATH)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 5
    assert body["limit"] == 50
    assert body["offset"] == 0
    assert ids(response) == ["fight-e5", "fight-e4", "fight-e2", "fight-e1", "fight-e3"]


def test_list_pagination_keeps_total_and_order(client):
    seed(client, STANDARD_EVENTS)

    response = client.get(BASE_PATH, params={"limit": 2, "offset": 1})

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 5
    assert body["limit"] == 2
    assert body["offset"] == 1
    assert ids(response) == ["fight-e4", "fight-e2"]


def test_list_empty_page_still_reports_total(client):
    seed(client, STANDARD_EVENTS)

    response = client.get(BASE_PATH, params={"limit": 2, "offset": 10})

    assert response.status_code == 200
    body = response.json()
    assert body["items"] == []
    assert body["total"] == 5


def test_list_filters_by_camera(client):
    seed(client, STANDARD_EVENTS)

    response = client.get(BASE_PATH, params={"camera_id": "CAM-001"})

    assert response.status_code == 200
    assert response.json()["total"] == 2
    assert ids(response) == ["fight-e2", "fight-e1"]


def test_list_filters_by_status(client):
    seed(client, STANDARD_EVENTS)

    response = client.get(BASE_PATH, params={"status": "active"})

    assert response.status_code == 200
    assert response.json()["total"] == 2
    assert ids(response) == ["fight-e1", "fight-e3"]


def test_list_filters_by_severity(client):
    seed(client, STANDARD_EVENTS)

    response = client.get(BASE_PATH, params={"severity": "high"})

    assert response.status_code == 200
    assert response.json()["total"] == 2
    assert ids(response) == ["fight-e5", "fight-e1"]


def test_list_filters_by_min_confidence(client):
    seed(client, STANDARD_EVENTS)

    response = client.get(BASE_PATH, params={"min_confidence": 0.9})

    assert response.status_code == 200
    assert response.json()["total"] == 2
    assert ids(response) == ["fight-e4", "fight-e1"]


def test_list_filters_from_inclusive(client):
    seed(client, STANDARD_EVENTS)

    response = client.get(BASE_PATH, params={"from": "2026-12-12T01:15:00Z"})

    assert response.status_code == 200
    assert response.json()["total"] == 3
    assert ids(response) == ["fight-e5", "fight-e4", "fight-e2"]


def test_list_filters_to_inclusive(client):
    seed(client, STANDARD_EVENTS)

    response = client.get(BASE_PATH, params={"to": "2026-12-12T01:15:00Z"})

    assert response.status_code == 200
    assert response.json()["total"] == 3
    assert ids(response) == ["fight-e2", "fight-e1", "fight-e3"]


def test_list_filters_by_time_range(client):
    seed(client, STANDARD_EVENTS)

    response = client.get(
        BASE_PATH,
        params={
            "from": "2026-12-11T23:00:00Z",
            "to": "2026-12-12T02:15:00Z",
        },
    )

    assert response.status_code == 200
    assert response.json()["total"] == 4
    assert ids(response) == ["fight-e4", "fight-e2", "fight-e1", "fight-e3"]


def test_list_combines_filters(client):
    seed(client, STANDARD_EVENTS)

    response = client.get(
        BASE_PATH,
        params={
            "camera_id": "CAM-001",
            "status": "active",
            "severity": "high",
            "min_confidence": 0.9,
            "from": "2026-12-12T00:00:00Z",
            "to": "2026-12-12T00:30:00Z",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert ids(response) == ["fight-e1"]


def test_list_combined_filters_can_match_nothing(client):
    seed(client, STANDARD_EVENTS)

    response = client.get(
        BASE_PATH, params={"camera_id": "CAM-003", "severity": "critical"}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["items"] == []
    assert body["total"] == 0


@pytest.mark.parametrize(
    "params",
    [
        {"limit": 0},
        {"limit": 500},
        {"offset": -1},
        {"min_confidence": 1.5},
        {"min_confidence": -0.1},
        {"status": "open"},
        {"severity": "extreme"},
        {"from": "not-a-date"},
        {"from": "2026-12-12T00:15:00"},
        {"to": "2026-12-12T00:15:00"},
        {"from": "2026-12-12T02:00:00Z", "to": "2026-12-12T01:00:00Z"},
    ],
)
def test_invalid_list_filters_return_422(client, params):
    response = client.get(BASE_PATH, params=params)

    assert response.status_code == 422, response.text
    body = response.json()
    assert body["error"]["code"] == "validation_error"
    assert body["error"]["details"]


def test_get_fight_event_returns_stored_event(client):
    seed(client, STANDARD_EVENTS)

    response = client.get(f"{BASE_PATH}/fight-e1")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["event_id"] == "fight-e1"
    assert body["camera_id"] == "CAM-001"
    assert body["status"] == "active"
    assert body["severity"] == "high"
    assert body["confidence"] == 0.95
    assert body["reviewed_by"] is None
    assert body["reviewed_at"] is None


def test_get_missing_fight_event_returns_404(client):
    response = client.get(f"{BASE_PATH}/fight-missing")

    assert response.status_code == 404
    body = response.json()
    assert body["error"]["code"] == "fight_not_found"
    assert body["error"]["details"]["event_id"] == "fight-missing"


@pytest.mark.parametrize("target", ["confirmed", "dismissed", "resolved"])
def test_patch_active_to_terminal_states(env, target):
    client, db_path = env
    seed(client, [make_event("fight-review")])

    response = client.patch(
        f"{BASE_PATH}/fight-review",
        json={"status": target, "note": f"operator set {target}"},
        headers={"X-User-Id": "operator-7"},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == target
    assert body["reviewed_by"] == "operator-7"
    assert body["reviewed_at"]

    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            """SELECT status, reviewed_by, reviewed_at, review_note
                 FROM fight_events WHERE event_id = 'fight-review'"""
        ).fetchone()
    finally:
        conn.close()
    assert row[0] == target
    assert row[1] == "operator-7"
    assert row[2]
    assert row[3] == f"operator set {target}"


def test_patch_uses_x_reviewer_header(client):
    seed(client, [make_event("fight-reviewer")])

    response = client.patch(
        f"{BASE_PATH}/fight-reviewer",
        json={"status": "confirmed"},
        headers={"X-Reviewer": "reviewer-2"},
    )

    assert response.status_code == 200
    assert response.json()["reviewed_by"] == "reviewer-2"


def test_patch_without_actor_uses_demo_operator(client):
    seed(client, [make_event("fight-default-actor")])

    response = client.patch(
        f"{BASE_PATH}/fight-default-actor", json={"status": "confirmed"}
    )

    assert response.status_code == 200
    assert response.json()["reviewed_by"] == "demo-operator"


def test_patch_missing_event_returns_404(client):
    response = client.patch(
        f"{BASE_PATH}/fight-missing", json={"status": "confirmed"}
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "fight_not_found"


def test_patch_terminal_event_returns_409(client):
    seed(client, [make_event("fight-confirmed", status="confirmed")])

    response = client.patch(
        f"{BASE_PATH}/fight-confirmed", json={"status": "dismissed"}
    )

    assert response.status_code == 409
    body = response.json()
    assert body["error"]["code"] == "invalid_status_transition"
    assert body["error"]["details"] == {
        "current": "confirmed",
        "requested": "dismissed",
    }


def test_patch_cannot_review_twice(client):
    seed(client, [make_event("fight-once")])

    first = client.patch(f"{BASE_PATH}/fight-once", json={"status": "confirmed"})
    second = client.patch(f"{BASE_PATH}/fight-once", json={"status": "resolved"})

    assert first.status_code == 200
    assert second.status_code == 409
    assert second.json()["error"]["details"] == {
        "current": "confirmed",
        "requested": "resolved",
    }


@pytest.mark.parametrize(
    "body",
    [
        {"status": "active"},
        {"status": "open"},
        {"status": "confirmed", "unexpected": True},
        {"status": "confirmed", "note": "x" * 501},
        {},
    ],
)
def test_patch_invalid_body_returns_422(client, body):
    seed(client, [make_event("fight-invalid-review")])

    response = client.patch(f"{BASE_PATH}/fight-invalid-review", json=body)

    assert response.status_code == 422, response.text
    body = response.json()
    assert body["error"]["code"] == "validation_error"
    assert body["error"]["details"]


def test_patch_does_not_mutate_unrelated_events(client):
    seed(client, [make_event("fight-a"), make_event("fight-b")])

    client.patch(f"{BASE_PATH}/fight-a", json={"status": "dismissed"})

    other = client.get(f"{BASE_PATH}/fight-b")

    assert other.status_code == 200
    assert other.json()["status"] == "active"
    assert other.json()["reviewed_at"] is None
