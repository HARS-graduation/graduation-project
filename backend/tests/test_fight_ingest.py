from __future__ import annotations

import copy
import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import build_app

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "api" / "samples"
INGEST_URL = "/api/v1/fights/ingest"


def load_sample() -> dict:
    return json.loads(
        (SAMPLES / "fight_event.sample.json").read_text(encoding="utf-8")
    )


def load_jsonl_samples() -> list[dict]:
    return [
        json.loads(line)
        for line in (SAMPLES / "fight_events.sample.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    ]


def make_event(**overrides) -> dict:
    event = load_sample()
    event.update(overrides)
    return event


@pytest.fixture()
def env(tmp_path):
    db_path = tmp_path / "fights.db"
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


def count_rows(db_path: Path) -> int:
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute("SELECT COUNT(*) FROM fight_events").fetchone()[0]
    finally:
        conn.close()


def test_ingest_valid_sample_returns_201(env):
    client, db_path = env
    payload = load_sample()

    response = client.post(INGEST_URL, json=payload)

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "accepted"
    assert body["event_id"] == payload["event_id"]
    assert body["camera_id"] == payload["camera_id"]
    assert body["duplicate"] is False
    assert body["received_at"]
    assert count_rows(db_path) == 1


def test_ingest_jsonl_samples_persists_every_event(env):
    client, db_path = env
    events = load_jsonl_samples()

    assert len(events) >= 3
    for event in events:
        response = client.post(INGEST_URL, json=event)
        assert response.status_code == 201, response.text
        assert response.json()["event_id"] == event["event_id"]

    assert count_rows(db_path) == len(events)


def test_ingest_persists_all_contract_fields(env):
    client, db_path = env
    payload = load_sample()

    assert client.post(INGEST_URL, json=payload).status_code == 201

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT * FROM fight_events WHERE event_id = ?", (payload["event_id"],)
        ).fetchone()
    finally:
        conn.close()

    assert row is not None
    assert row["camera_id"] == payload["camera_id"]
    assert row["schema_version"] == payload["schema_version"]
    assert row["confidence"] == pytest.approx(payload["confidence"])
    assert row["severity"] == payload["severity"]
    assert row["status"] == payload["status"]
    assert row["frame_id"] == payload["frame_id"]
    assert json.loads(row["involved_track_ids"]) == payload["involved_track_ids"]
    assert json.loads(row["bounding_boxes"]) == payload["bounding_boxes"]
    assert json.loads(row["metadata_json"]) == payload["metadata"]
    assert row["clip_url"] == payload["clip_url"]
    assert row["snapshot_url"] == payload["snapshot_url"]
    assert row["reviewed_by"] is None
    assert row["reviewed_at"] is None


def test_duplicate_event_id_returns_200_without_new_row(env):
    client, db_path = env
    payload = load_sample()

    first = client.post(INGEST_URL, json=payload)
    second = client.post(INGEST_URL, json=payload)

    assert first.status_code == 201
    assert second.status_code == 200, second.text
    body = second.json()
    assert body["duplicate"] is True
    assert body["event_id"] == payload["event_id"]
    assert body["camera_id"] == payload["camera_id"]
    assert body["received_at"] == first.json()["received_at"]
    assert count_rows(db_path) == 1


def test_duplicate_is_idempotent_even_when_payload_changes(env):
    client, db_path = env
    payload = load_sample()
    changed = make_event(confidence=0.42, severity="low")

    assert client.post(INGEST_URL, json=payload).status_code == 201
    second = client.post(INGEST_URL, json=changed)

    assert second.status_code == 200
    assert second.json()["duplicate"] is True
    assert count_rows(db_path) == 1

    conn = sqlite3.connect(db_path)
    try:
        stored = conn.execute(
            "SELECT confidence, severity FROM fight_events WHERE event_id = ?",
            (payload["event_id"],),
        ).fetchone()
    finally:
        conn.close()
    assert stored == (payload["confidence"], payload["severity"])


def test_ingest_minimal_payload_applies_defaults(env):
    client, db_path = env
    payload = {
        "schema_version": "1.0",
        "event_id": "fight-cam-004-20261212T010000Z",
        "camera_id": "CAM-004",
        "timestamp": "2026-12-12T01:00:00Z",
        "confidence": 0.5,
        "severity": "low",
    }

    response = client.post(INGEST_URL, json=payload)

    assert response.status_code == 201, response.text
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            """SELECT schema_version, status, involved_track_ids, bounding_boxes,
                      metadata_json, start_time, end_time, frame_id
                 FROM fight_events WHERE event_id = ?""",
            (payload["event_id"],),
        ).fetchone()
    finally:
        conn.close()

    assert row[0] == "1.0"
    assert row[1] == "active"
    assert json.loads(row[2]) == []
    assert json.loads(row[3]) == []
    assert json.loads(row[4]) is None
    assert row[5] is None
    assert row[6] is None
    assert row[7] is None


def test_ingest_requires_api_key_when_configured(tmp_path):
    app = build_app(
        Settings(
            db_path=tmp_path / "secured-fights.db",
            ingest_api_key="secret-key",
            seed_demo_cameras=True,
        )
    )
    payload = load_sample()

    with TestClient(app) as secured:
        missing = secured.post(INGEST_URL, json=payload)
        assert missing.status_code == 401
        assert missing.json()["error"]["code"] == "invalid_api_key"

        wrong = secured.post(
            INGEST_URL, json=payload, headers={"X-API-Key": "wrong-key"}
        )
        assert wrong.status_code == 401
        assert wrong.json()["error"]["code"] == "invalid_api_key"

        accepted = secured.post(
            INGEST_URL, json=payload, headers={"X-API-Key": "secret-key"}
        )
        assert accepted.status_code == 201


def test_ingest_unknown_camera_returns_404(env):
    client, db_path = env
    payload = make_event(camera_id="CAM-999")

    response = client.post(INGEST_URL, json=payload)

    assert response.status_code == 404, response.text
    body = response.json()
    assert body["error"]["code"] == "unknown_camera"
    assert body["error"]["details"]["camera_id"] == "CAM-999"
    assert count_rows(db_path) == 0


def test_invalid_sample_is_rejected_with_422(env):
    client, db_path = env
    payload = json.loads(
        (SAMPLES / "fight_event.invalid.json").read_text(encoding="utf-8")
    )

    response = client.post(INGEST_URL, json=payload)

    assert response.status_code == 422, response.text
    body = response.json()
    assert body["error"]["code"] == "validation_error"
    assert body["error"]["details"]
    assert count_rows(db_path) == 0


@pytest.mark.parametrize(
    "field,value",
    [
        ("confidence", 1.5),
        ("confidence", -0.1),
        ("severity", "extreme"),
        ("status", "open"),
        ("camera_id", "camera-001"),
        ("timestamp", "2026-12-12T00:15:00"),
        ("timestamp", "not-a-date"),
        ("frame_id", -1),
        ("event_id", ""),
        ("schema_version", "v1"),
        ("involved_track_ids", [7, 7]),
        ("involved_track_ids", [""]),
        ("bounding_boxes", [{"x1": 10.0, "y1": 10.0, "x2": 10.0, "y2": 20.0}]),
        ("bounding_boxes", [{"x1": 10.0, "y1": 10.0, "x2": 20.0, "y2": 10.0}]),
        ("bounding_boxes", [{"x1": -1.0, "y1": 10.0, "x2": 20.0, "y2": 30.0}]),
        ("bounding_boxes", [{"x1": 10.0, "y1": 10.0, "x2": 20.0}]),
        ("bounding_boxes", [{"x1": 10.0, "y1": 10.0, "x2": 20.0, "y2": 30.0, "x3": 1}]),
        ("metadata", "not-an-object"),
        ("unexpected", True),
    ],
)
def test_malformed_payload_returns_422(env, field, value):
    client, db_path = env
    payload = make_event()
    payload[field] = value

    response = client.post(INGEST_URL, json=payload)

    assert response.status_code == 422, response.text
    body = response.json()
    assert body["error"]["code"] == "validation_error"
    assert body["error"]["details"]
    assert count_rows(db_path) == 0


@pytest.mark.parametrize(
    "field",
    ["schema_version", "event_id", "camera_id", "timestamp", "confidence", "severity"],
)
def test_missing_required_field_returns_422(env, field):
    client, db_path = env
    payload = copy.deepcopy(load_sample())
    payload.pop(field)

    response = client.post(INGEST_URL, json=payload)

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "validation_error"
    assert count_rows(db_path) == 0


def test_malformed_json_returns_422(env):
    client, _ = env

    response = client.post(
        INGEST_URL,
        content=b'{"event_id": "broken"',
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_ingest_error_envelope_matches_project_convention(env):
    client, _ = env

    response = client.post(INGEST_URL, json=make_event(camera_id="CAM-999"))

    body = response.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message", "details"}
    assert body["error"]["message"]
