"""Tests for the final pipeline (Task 2.5): Rana's lifecycle manager and JSON
formatter (Tasks 3.2 / 3.3), the backend client and the end-to-end pipeline.

Run:  python -m pytest tests -q
"""
from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import cv2
import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
SCHEMA = ROOT / "configs" / "tracking.schema.json"
TRACKER_YAML = ROOT.parent / "Task_1.3" / "botsort_noreid_90.yaml"

from person_detection import Frame  # noqa: E402
from person_detection.backend_client import BackendClient, BackendError  # noqa: E402
from person_detection.integrated_tracker import TrackLifecycleManager  # noqa: E402
from person_detection.tracker_adapter import Track  # noqa: E402

jsonschema = pytest.importorskip("jsonschema")
from person_detection.tracking_json import TrackingJSONFormatter  # noqa: E402


# ------------------------------------------------------------ lifecycle (3.2)
def _ids(*ids):
    return pd.DataFrame({"track_id": list(ids)})


def test_lifecycle_new_active_lost_recovered_removed():
    lm = TrackLifecycleManager(track_buffer=3)
    lm.update(1, _ids(1, 2))
    lm.update(2, _ids(1, 2))
    lm.update(3, _ids(1))          # 2 disappears -> LOST
    lm.update(4, _ids(1, 2))       # 2 back -> RECOVERED
    for f in range(5, 10):         # 2 gone for > 3 frames -> REMOVED
        lm.update(f, _ids(1))
    states_2 = [e["state"] for e in lm.events if e["track_id"] == 2]
    assert states_2 == ["NEW", "ACTIVE", "LOST", "RECOVERED", "ACTIVE", "LOST", "REMOVED"]
    assert lm.tracks[1]["state"] == "ACTIVE" and lm.tracks[2]["state"] == "REMOVED"


def test_lifecycle_rejects_reused_removed_id():
    lm = TrackLifecycleManager(track_buffer=1)
    lm.update(1, _ids(5))
    lm.update(2, _ids())
    lm.update(3, _ids())           # REMOVED
    with pytest.raises(ValueError):
        lm.update(4, _ids(5))


# ---------------------------------------------------------- JSON output (3.3)
@pytest.fixture(scope="module")
def formatter():
    return TrackingJSONFormatter(str(SCHEMA))


def _frame():
    return Frame("CAM-001", 7, 233.3, np.zeros((720, 1280, 3), np.uint8))


def _track(tid=1, x=100, y=50, w=80, h=200, conf=0.91):
    return Track("CAM-001", 7, 233.3, tid, x, y, w, h, conf)


def test_formatter_valid_payload(formatter):
    p = formatter.format_frame(_frame(), [_track(1), _track(2, x=400)], "2026-12-02T10:00:00.233Z")
    assert p["frame_id"] == 7 and p["frame_width"] == 1280 and p["frame_height"] == 720
    assert p["tracks"][0] == {"track_id": 1, "global_id": None, "bbox": [100.0, 50.0, 180.0, 250.0],
                              "confidence": 0.91, "class_name": "person"}
    json.dumps(p)  # serializable


def test_formatter_empty_frame_is_valid(formatter):
    assert formatter.format_frame(_frame(), [], "2026-12-02T10:00:00Z")["tracks"] == []


@pytest.mark.parametrize("bad, err", [
    ([_track(1, x=1250, w=80)], "box outside the frame"),
    ([_track(1), _track(1, x=500)], "duplicate track ID"),
    ([_track(0)], "track ID must be > 0"),
    ([_track(1, conf=1.5)], "confidence > 1"),
])
def test_formatter_rejects_bad_tracks(formatter, bad, err):
    with pytest.raises(ValueError):
        formatter.format_frame(_frame(), bad, "2026-12-02T10:00:00Z")


def test_formatter_requires_timezone(formatter):
    with pytest.raises(ValueError):
        formatter.format_frame(_frame(), [_track()], "2026-12-02T10:00:00")


# ------------------------------------------------------------ backend client
class _FakeBackend(BaseHTTPRequestHandler):
    script = []      # list of status codes to return for ingest, in order
    received = []
    cameras = set()

    def log_message(self, *a):
        pass

    def _send(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._send(200, {"status": "ok"})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/api/v1/cameras":
            if body["camera_id"] in self.cameras:
                return self._send(409, {"error": {"code": "conflict"}})
            self.cameras.add(body["camera_id"])
            return self._send(201, body)
        code = self.script.pop(0) if self.script else 201
        if code == 201:
            self.received.append(body)
        self._send(code, {"accepted": code == 201})


@pytest.fixture
def fake_backend():
    _FakeBackend.script, _FakeBackend.received, _FakeBackend.cameras = [], [], set()
    srv = HTTPServer(("127.0.0.1", 0), _FakeBackend)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def test_client_sends_and_registers_camera(fake_backend):
    c = BackendClient(fake_backend, backoff_s=0.01)
    assert c.health()["status"] == "ok"
    assert c.ensure_camera("CAM-001") == "created"
    assert c.ensure_camera("CAM-001") == "exists"
    c.send_frame({"camera_id": "CAM-001", "timestamp": "2026-12-02T10:00:00Z", "frame_id": 1, "tracks": []})
    assert c.sent == 1 and _FakeBackend.received[0]["frame_id"] == 1


def test_client_retries_5xx_but_not_4xx(fake_backend):
    c = BackendClient(fake_backend, retries=2, backoff_s=0.01)
    _FakeBackend.script = [503, 500]                     # two failures, then success
    c.send_frame({"frame_id": 2})
    assert c.sent == 1
    _FakeBackend.script = [400]                          # client error: no retry, reported
    with pytest.raises(BackendError):
        c.send_frame({"frame_id": 3})
    assert c.failed == 1 and _FakeBackend.script == []


def test_client_gives_up_when_backend_is_down():
    c = BackendClient("http://127.0.0.1:9", retries=1, backoff_s=0.01, timeout_s=0.5)
    with pytest.raises(BackendError):
        c.send_frame({"frame_id": 1})


# --------------------------------------------------- end-to-end (needs weights)
def _weights():
    try:
        import ultralytics  # noqa: F401
    except ImportError:
        return None
    for p in (Path.cwd() / "yolo11n.pt", ROOT / "yolo11n.pt"):
        if p.exists():
            return str(p)
    return None


@pytest.mark.skipif(_weights() is None, reason="ultralytics or yolo11n.pt not available")
def test_pipeline_end_to_end_on_synthetic_video(tmp_path):
    from jsonschema import Draft202012Validator

    from person_detection.detector import DetectorConfig
    from person_detection.tracking_pipeline import TrackingPipeline

    video = tmp_path / "v.avi"
    w = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"MJPG"), 10, (320, 240))
    for k in range(8):
        w.write(np.full((240, 320, 3), 40 + k * 10, np.uint8))
    w.release()

    p = TrackingPipeline(str(TRACKER_YAML), str(SCHEMA), DetectorConfig(model=_weights(), device="cpu"))
    frames = list(p.run(str(video), camera_id="CAM-TEST"))
    assert [f["frame_id"] for f in frames] == list(range(1, 9))
    schema = json.load(open(SCHEMA))
    v = Draft202012Validator({"$schema": schema["$schema"], "$defs": schema["$defs"],
                              "$ref": "#/$defs/TrackingFrameIngest"})
    for f in frames:
        v.validate(f)
        assert f["camera_id"] == "CAM-TEST" and f["frame_width"] == 320
    ts = [f["timestamp"] for f in frames]
    assert ts == sorted(ts)  # timestamps increase with the frames
