from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = ROOT / "api" / "fight.schema.json"
SAMPLES = ROOT / "api" / "samples"

SCHEMA = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
EVENT_SAMPLE = json.loads(
    (SAMPLES / "fight_event.sample.json").read_text(encoding="utf-8")
)


def validator(definition: str) -> Draft202012Validator:
    return Draft202012Validator(
        {"$ref": f"#/$defs/{definition}", "$defs": SCHEMA["$defs"]}
    )


def event_errors(event: dict) -> list:
    return list(validator("FightEvent").iter_errors(event))


def test_schema_is_valid_draft_2020_12():
    Draft202012Validator.check_schema(SCHEMA)


def test_sample_fight_event_is_valid():
    assert event_errors(EVENT_SAMPLE) == []


def test_jsonl_samples_are_all_valid():
    lines = [
        line
        for line in (SAMPLES / "fight_events.sample.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    ]

    assert len(lines) >= 3
    for line in lines:
        assert event_errors(json.loads(line)) == []


def test_websocket_alert_sample_is_valid():
    sample = json.loads(
        (SAMPLES / "fight_ws_alert.sample.json").read_text(encoding="utf-8")
    )
    assert list(validator("FightAlertEnvelope").iter_errors(sample)) == []


def test_invalid_sample_file_is_rejected():
    invalid = json.loads(
        (SAMPLES / "fight_event.invalid.json").read_text(encoding="utf-8")
    )
    assert event_errors(invalid)


@pytest.mark.parametrize(
    "field",
    ["schema_version", "event_id", "camera_id", "timestamp", "confidence", "severity"],
)
def test_missing_required_field_is_rejected(field):
    event = copy.deepcopy(EVENT_SAMPLE)
    event.pop(field)
    assert event_errors(event)


@pytest.mark.parametrize(
    "field,value",
    [
        ("camera_id", "camera-001"),
        ("camera_id", ""),
        ("confidence", 1.5),
        ("confidence", -0.1),
        ("severity", "extreme"),
        ("status", "open"),
        ("timestamp", "2026-12-12T00:15:00"),
        ("timestamp", "not-a-date"),
        ("frame_id", -1),
        ("involved_track_ids", [{"track_id": 1}]),
        ("bounding_boxes", [{"x1": 10.0, "y1": 10.0, "x2": 20.0}]),
        ("bounding_boxes", [{"x1": -1.0, "y1": 10.0, "x2": 20.0, "y2": 30.0}]),
        ("metadata", "not-an-object"),
        ("unexpected", True),
    ],
)
def test_invalid_field_value_is_rejected(field, value):
    event = copy.deepcopy(EVENT_SAMPLE)
    event[field] = value
    assert event_errors(event)


def test_optional_fields_accept_null_and_empty_arrays():
    event = copy.deepcopy(EVENT_SAMPLE)
    event["start_time"] = None
    event["end_time"] = None
    event["frame_id"] = None
    event["clip_url"] = None
    event["snapshot_url"] = None
    event["metadata"] = None
    event["bounding_boxes"] = []
    event["involved_track_ids"] = []
    assert event_errors(event) == []


def test_minimal_event_is_valid_and_status_defaults_to_active():
    event = {
        "schema_version": "1.0",
        "event_id": "fight-cam-004-20261212T010000Z",
        "camera_id": "CAM-004",
        "timestamp": "2026-12-12T01:00:00Z",
        "confidence": 0.5,
        "severity": "low",
    }

    assert event_errors(event) == []
    status = SCHEMA["$defs"]["FightEvent"]["properties"]["status"]
    assert status["default"] == "active"


def test_list_response_shape_is_valid():
    stored = copy.deepcopy(EVENT_SAMPLE)
    stored["status"] = "active"
    stored["received_at"] = "2026-12-12T00:15:01Z"
    payload = {"items": [stored], "total": 1, "limit": 50, "offset": 0}

    assert list(validator("FightListResponse").iter_errors(payload)) == []


def test_review_update_shape_is_valid():
    update = {"status": "confirmed", "note": "reviewed by operator"}

    assert list(validator("FightReviewUpdate").iter_errors(update)) == []
    assert list(validator("FightReviewUpdate").iter_errors({"status": "active"}))
    assert list(
        validator("FightReviewUpdate").iter_errors(
            {"status": "confirmed", "extra": 1}
        )
    )


def test_websocket_envelope_rejects_unknown_type():
    sample = json.loads(
        (SAMPLES / "fight_ws_alert.sample.json").read_text(encoding="utf-8")
    )
    sample["type"] = "tracking_frame"

    assert list(validator("FightAlertEnvelope").iter_errors(sample))
