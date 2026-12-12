from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import build_app

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import stream_ai_fights as streamer

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "api" / "samples" / "fight_events.sample.jsonl"
BASE_URL = "http://testserver"
GLOBAL_WS = "/api/v1/ws/fights"


def make_settings(db_path: Path, api_key: str | None = None) -> Settings:
    return Settings(
        db_path=db_path,
        ingest_api_key=api_key,
        seed_demo_cameras=True,
    )


@pytest.fixture()
def env(tmp_path):
    db_path = tmp_path / "fight-pipeline.db"
    app = build_app(make_settings(db_path))
    with TestClient(app) as client:
        yield client, db_path, app


@pytest.fixture()
def secured_env(tmp_path):
    db_path = tmp_path / "fight-pipeline-secured.db"
    app = build_app(make_settings(db_path, api_key="secret-key"))
    with TestClient(app) as client:
        yield client, db_path, app


def install_transport(monkeypatch, client: TestClient) -> None:
    def fake_http_json(method, url, payload=None, api_key=None, timeout=15.0):
        parts = urlsplit(url)
        path = parts.path
        if parts.query:
            path = f"{path}?{parts.query}"
        headers = {}
        if api_key:
            headers["X-API-Key"] = api_key
        response = client.request(method, path, json=payload, headers=headers)
        try:
            body = response.json()
        except ValueError:
            body = response.text
        return response.status_code, body

    monkeypatch.setattr(streamer, "http_json", fake_http_json)


def patch_sleep(monkeypatch) -> list[float]:
    delays: list[float] = []
    original = streamer.time

    class FakeTime:
        @staticmethod
        def sleep(seconds: float) -> None:
            delays.append(seconds)

        @staticmethod
        def perf_counter() -> float:
            return original.perf_counter()

    monkeypatch.setattr(streamer, "time", FakeTime)
    return delays


def load_events() -> list[dict]:
    raw_events = streamer.read_events(SAMPLE)
    return [
        streamer.normalize_event(raw, index)
        for index, raw in enumerate(raw_events, start=1)
    ]


def count_rows(db_path: Path) -> int:
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute("SELECT COUNT(*) FROM fight_events").fetchone()[0]
    finally:
        conn.close()


def raw_event(**overrides) -> dict:
    event = {
        "camera_id": "CAM-001",
        "timestamp": "2026-12-12T03:00:00Z",
        "confidence": 0.82,
    }
    event.update(overrides)
    return event


def test_stream_sample_persists_and_broadcasts(env, monkeypatch):
    client, db_path, _ = env
    install_transport(monkeypatch, client)
    events = load_events()

    with client.websocket_connect(GLOBAL_WS) as global_ws:
        stats = streamer.stream_events(
            BASE_URL,
            events,
            api_key=None,
            interval=0.0,
            max_retries=0,
            backoff_base=0.0,
        )
        alerts = [global_ws.receive_json() for _ in range(len(events))]

    assert stats.accepted == len(events)
    assert stats.duplicate == 0
    assert stats.failed == 0
    assert count_rows(db_path) == len(events)
    assert [alert["event"]["event_id"] for alert in alerts] == [
        event["event_id"] for event in events
    ]
    assert all(alert["type"] == "fight_alert" for alert in alerts)

    for event in events:
        response = client.get(f"/api/v1/fights/{event['event_id']}")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["camera_id"] == event["camera_id"]
        assert body["confidence"] == pytest.approx(event["confidence"])


def test_stream_sample_reaches_camera_scoped_subscriber(env, monkeypatch):
    client, _, _ = env
    install_transport(monkeypatch, client)
    events = load_events()

    with client.websocket_connect("/api/v1/ws/fights/CAM-001") as camera_ws:
        streamer.stream_events(
            BASE_URL,
            events,
            api_key=None,
            interval=0.0,
            max_retries=0,
            backoff_base=0.0,
        )
        alert = camera_ws.receive_json()

    assert alert["type"] == "fight_alert"
    assert alert["event"]["camera_id"] == "CAM-001"
    assert alert["event"]["event_id"] == events[0]["event_id"]


def test_rerun_reports_duplicates_without_extra_rows_or_alerts(env, monkeypatch):
    client, db_path, app = env
    install_transport(monkeypatch, client)
    events = load_events()

    calls: list[str] = []
    original = app.state.fight_manager.broadcast

    async def spy(camera_id, payload):
        calls.append(payload["type"])
        await original(camera_id, payload)

    monkeypatch.setattr(app.state.fight_manager, "broadcast", spy)

    first = streamer.stream_events(
        BASE_URL, events, None, 0.0, 0, 0.0
    )
    assert first.accepted == len(events)
    assert len(calls) == len(events)

    second = streamer.stream_events(
        BASE_URL, events, None, 0.0, 0, 0.0
    )

    assert second.accepted == 0
    assert second.duplicate == len(events)
    assert second.failed == 0
    assert count_rows(db_path) == len(events)
    assert len(calls) == len(events)


def test_normalize_raw_detector_payload():
    event = streamer.normalize_event(
        {
            "camera_id": "CAM-009",
            "timestamp": "2026-12-12T01:02:03Z",
            "confidence": 0.93,
            "track_ids": [4, "trk-9"],
            "bboxes": [
                [10, 20, 110, 220],
                {
                    "bbox": [30, 40, 130, 240],
                    "track_id": 9,
                    "confidence": 0.81,
                },
            ],
        },
        index=7,
    )

    assert event["schema_version"] == "1.0"
    assert event["event_id"].startswith("fight-cam-009-")
    assert event["involved_track_ids"] == [4, "trk-9"]
    assert event["bounding_boxes"] == [
        {"x1": 10.0, "y1": 20.0, "x2": 110.0, "y2": 220.0},
        {
            "x1": 30.0,
            "y1": 40.0,
            "x2": 130.0,
            "y2": 240.0,
            "track_id": 9,
            "confidence": 0.81,
        },
    ]
    assert event["severity"] == "critical"
    assert "track_ids" not in event
    assert "bboxes" not in event


def test_normalized_raw_event_is_accepted_by_the_api(env, monkeypatch):
    client, db_path, _ = env
    install_transport(monkeypatch, client)
    event = streamer.normalize_event(
        {
            "camera_id": "CAM-001",
            "timestamp": "2026-12-12T04:00:00Z",
            "confidence": 0.81,
            "track_ids": [3, 5],
            "boxes": [[10, 20, 30, 40]],
        },
        index=1,
    )

    stats = streamer.stream_events(
        BASE_URL,
        [event],
        api_key=None,
        interval=0.0,
        max_retries=0,
        backoff_base=0.0,
    )

    assert stats.accepted == 1
    assert count_rows(db_path) == 1
    stored = client.get(f"/api/v1/fights/{event['event_id']}").json()
    assert stored["severity"] == "high"
    assert stored["involved_track_ids"] == [3, 5]
    box = stored["bounding_boxes"][0]
    assert (box["x1"], box["y1"], box["x2"], box["y2"]) == (
        10.0,
        20.0,
        30.0,
        40.0,
    )


@pytest.mark.parametrize(
    ("confidence", "severity"),
    [
        (0.95, "critical"),
        (0.8, "high"),
        (0.6, "medium"),
        (0.2, "low"),
    ],
)
def test_normalize_derives_severity_from_confidence(confidence, severity):
    event = streamer.normalize_event(
        raw_event(confidence=confidence),
        index=1,
    )

    assert event["severity"] == severity


def test_compliant_event_passes_through_unchanged():
    original = streamer.read_events(SAMPLE)[0]

    assert streamer.normalize_event(original, index=1) == original


def test_request_with_retries_uses_exponential_backoff(monkeypatch):
    calls: list[str] = []
    responses = [503, 503, 201]

    def fake_http_json(method, url, payload=None, api_key=None, timeout=15.0):
        calls.append(url)
        status = responses[len(calls) - 1]
        if status == 201:
            return status, {"status": "accepted"}
        return status, {
            "error": {
                "code": "database_unavailable",
                "message": "database is locked",
            }
        }

    monkeypatch.setattr(streamer, "http_json", fake_http_json)
    delays = patch_sleep(monkeypatch)

    status, body = streamer.request_with_retries(
        "POST",
        f"{BASE_URL}/api/v1/fights/ingest",
        payload=raw_event(),
        api_key=None,
        max_retries=3,
        backoff_base=0.5,
    )

    assert status == 201
    assert body == {"status": "accepted"}
    assert len(calls) == 3
    assert delays == [0.5, 1.0]


def test_request_with_retries_recovers_from_connection_error(monkeypatch):
    calls: list[str] = []

    def fake_http_json(method, url, payload=None, api_key=None, timeout=15.0):
        calls.append(url)
        if len(calls) == 1:
            raise streamer.ApiUnreachable("connection refused")
        return 201, {"status": "accepted"}

    monkeypatch.setattr(streamer, "http_json", fake_http_json)
    delays = patch_sleep(monkeypatch)

    status, _ = streamer.request_with_retries(
        "POST",
        f"{BASE_URL}/api/v1/fights/ingest",
        payload=raw_event(),
        api_key=None,
        max_retries=2,
        backoff_base=0.25,
    )

    assert status == 201
    assert len(calls) == 2
    assert delays == [0.25]


def test_http_json_wraps_timeouts(monkeypatch):
    def fake_urlopen(*args, **kwargs):
        raise TimeoutError("timed out")

    monkeypatch.setattr(streamer.urllib.request, "urlopen", fake_urlopen)

    with pytest.raises(streamer.ApiUnreachable):
        streamer.http_json("GET", f"{BASE_URL}/health")


def test_request_with_retries_stops_after_budget(monkeypatch):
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
    delays = patch_sleep(monkeypatch)

    status, body = streamer.request_with_retries(
        "POST",
        f"{BASE_URL}/api/v1/fights/ingest",
        payload=raw_event(),
        api_key=None,
        max_retries=2,
        backoff_base=0.1,
    )

    assert status == 503
    assert body["error"]["code"] == "database_unavailable"
    assert len(calls) == 3
    assert delays == [0.1, 0.2]


def test_stream_events_stops_cleanly_when_backend_unreachable(monkeypatch):
    def fake_http_json(method, url, payload=None, api_key=None, timeout=15.0):
        raise streamer.ApiUnreachable("connection refused")

    monkeypatch.setattr(streamer, "http_json", fake_http_json)
    delays = patch_sleep(monkeypatch)
    events = [
        streamer.normalize_event(raw_event(event_id="first"), index=1),
        streamer.normalize_event(raw_event(event_id="second"), index=2),
    ]

    stats = streamer.stream_events(
        BASE_URL,
        events,
        api_key=None,
        interval=0.0,
        max_retries=2,
        backoff_base=0.5,
    )

    assert stats.sent == 1
    assert stats.accepted == 0
    assert stats.duplicate == 0
    assert stats.failed == 1
    assert delays == [0.5, 1.0]


def test_main_reports_unreachable_without_traceback(
    monkeypatch, tmp_path, capsys
):
    def fake_http_json(method, url, payload=None, api_key=None, timeout=15.0):
        raise streamer.ApiUnreachable("connection refused")

    monkeypatch.setattr(streamer, "http_json", fake_http_json)
    patch_sleep(monkeypatch)
    input_path = tmp_path / "events.jsonl"
    input_path.write_text(json.dumps(raw_event()), encoding="utf-8")

    code = streamer.main(
        [
            "--input",
            str(input_path),
            "--base-url",
            BASE_URL,
            "--max-retries",
            "0",
            "--backoff-base",
            "0",
        ]
    )

    captured = capsys.readouterr()
    assert code == 1
    assert "Fight replay summary" in captured.out
    assert "connection error" in captured.err


def test_stream_handles_401_without_crashing(secured_env, monkeypatch, capsys):
    client, db_path, _ = secured_env
    install_transport(monkeypatch, client)
    events = [
        streamer.normalize_event(raw_event(event_id="secured"), index=1)
    ]

    stats = streamer.stream_events(
        BASE_URL,
        events,
        api_key=None,
        interval=0.0,
        max_retries=0,
        backoff_base=0.0,
    )

    captured = capsys.readouterr()
    assert stats.failed == 1
    assert stats.accepted == 0
    assert count_rows(db_path) == 0
    assert "invalid" in captured.err.lower()


def test_stream_authenticates_with_api_key(secured_env, monkeypatch):
    client, db_path, _ = secured_env
    install_transport(monkeypatch, client)
    events = [
        streamer.normalize_event(raw_event(event_id="secured"), index=1)
    ]

    stats = streamer.stream_events(
        BASE_URL,
        events,
        api_key="secret-key",
        interval=0.0,
        max_retries=0,
        backoff_base=0.0,
    )

    assert stats.accepted == 1
    assert stats.failed == 0
    assert count_rows(db_path) == 1


def test_stream_handles_404_unknown_camera(env, monkeypatch, capsys):
    client, db_path, _ = env
    install_transport(monkeypatch, client)
    event = streamer.normalize_event(
        raw_event(camera_id="CAM-999", event_id="missing-camera"),
        index=1,
    )

    stats = streamer.stream_events(
        BASE_URL,
        [event],
        api_key=None,
        interval=0.0,
        max_retries=0,
        backoff_base=0.0,
    )

    captured = capsys.readouterr()
    assert stats.failed == 1
    assert stats.accepted == 0
    assert count_rows(db_path) == 0
    assert "not registered" in captured.err.lower()


def test_stream_handles_422_validation_error(env, monkeypatch, capsys):
    client, db_path, _ = env
    install_transport(monkeypatch, client)
    event = streamer.normalize_event(
        {
            "camera_id": "CAM-001",
            "schema_version": "1.0",
            "event_id": "bad-confidence",
            "timestamp": "2026-12-12T03:00:00Z",
            "confidence": 1.5,
            "severity": "high",
        },
        index=1,
    )

    stats = streamer.stream_events(
        BASE_URL,
        [event],
        api_key=None,
        interval=0.0,
        max_retries=0,
        backoff_base=0.0,
    )

    captured = capsys.readouterr()
    assert stats.failed == 1
    assert count_rows(db_path) == 0
    assert "validation" in captured.err.lower()


def test_ensure_cameras_registers_missing_camera(env, monkeypatch):
    client, db_path, _ = env
    install_transport(monkeypatch, client)

    streamer.ensure_cameras(BASE_URL, ["CAM-099"], api_key=None)

    response = client.get("/api/v1/cameras/CAM-099")
    assert response.status_code == 200, response.text

    event = streamer.normalize_event(
        raw_event(camera_id="CAM-099", event_id="new-camera"),
        index=1,
    )
    stats = streamer.stream_events(
        BASE_URL,
        [event],
        api_key=None,
        interval=0.0,
        max_retries=0,
        backoff_base=0.0,
    )

    assert stats.accepted == 1
    assert count_rows(db_path) == 1


def test_main_streams_the_sample_file(env, monkeypatch):
    client, db_path, _ = env
    install_transport(monkeypatch, client)

    code = streamer.main(
        [
            "--input",
            str(SAMPLE),
            "--base-url",
            BASE_URL,
            "--max-retries",
            "0",
            "--backoff-base",
            "0",
        ]
    )

    assert code == 0
    assert count_rows(db_path) == len(load_events())


def test_main_ensure_cameras_registers_before_streaming(
    env, monkeypatch, tmp_path
):
    client, db_path, _ = env
    install_transport(monkeypatch, client)
    input_path = tmp_path / "raw-events.jsonl"
    input_path.write_text(
        json.dumps(raw_event(camera_id="CAM-077")),
        encoding="utf-8",
    )

    code = streamer.main(
        [
            "--input",
            str(input_path),
            "--base-url",
            BASE_URL,
            "--ensure-cameras",
            "--max-retries",
            "0",
            "--backoff-base",
            "0",
        ]
    )

    assert code == 0
    assert client.get("/api/v1/cameras/CAM-077").status_code == 200
    assert count_rows(db_path) == 1
