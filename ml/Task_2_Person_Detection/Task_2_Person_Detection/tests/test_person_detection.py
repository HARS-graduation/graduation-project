"""Unit tests for Tasks 2.2 - 2.4.  Run:  python -m pytest tests -q

Tests that need model weights are skipped automatically if Ultralytics or the
weights are not available.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from person_detection import Detection, FrameDetections, VideoSource  # noqa: E402
from person_detection.metrics import average_precision, evaluate_detections, iou_xywh, match_detections  # noqa: E402


# --------------------------------------------------------------------- helpers
@pytest.fixture
def synthetic_video(tmp_path):
    """10-frame 320x240 video at 10 FPS; frame k has the value k*20 in every pixel."""
    path = tmp_path / "synthetic.avi"
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 10, (320, 240))
    for k in range(10):
        w.write(np.full((240, 320, 3), k * 20, dtype=np.uint8))
    w.release()
    return str(path)


# ---------------------------------------------------------------- 2.2 video
def test_file_frames_are_1_based_and_timestamped(synthetic_video):
    with VideoSource(synthetic_video, camera_id="cam-x") as src:
        frames = list(src)
    assert [f.frame_id for f in frames] == list(range(1, 11))
    assert frames[0].timestamp_ms == 0.0
    assert frames[3].timestamp_ms == pytest.approx(300.0)  # (4-1)/10 FPS
    assert all(f.camera_id == "cam-x" for f in frames)
    assert frames[0].image.shape == (240, 320, 3)
    assert not src.is_live and src.frame_count == 10


def test_frame_stride_keeps_original_ids(synthetic_video):
    with VideoSource(synthetic_video, frame_stride=3) as src:
        ids = [f.frame_id for f in src]
    assert ids == [1, 4, 7, 10]  # ids stay aligned with the GT numbering


def test_max_width_downscales_and_records_scale(synthetic_video):
    with VideoSource(synthetic_video, max_width=160) as src:
        f = next(iter(src))
    assert f.image.shape[:2] == (120, 160)
    assert f.scale == pytest.approx(0.5)


def test_max_frames(synthetic_video):
    with VideoSource(synthetic_video, max_frames=4) as src:
        assert len(list(src)) == 4


def test_bad_source_raises(tmp_path):
    with pytest.raises(IOError):
        VideoSource(str(tmp_path / "missing.mp4"))


def test_invalid_stride():
    with pytest.raises(ValueError):
        VideoSource("whatever.mp4", frame_stride=0)


# --------------------------------------------------------------- 2.3 schema
def _fd():
    return FrameDetections("cam-01", 7, 200.0, 1280, 720, [
        Detection(10, 20, 110, 320, 0.9), Detection(500, 100, 540, 160, 0.15),
    ])


def test_detection_geometry():
    d = Detection(10, 20, 110, 320, 0.9)
    assert (d.width, d.height) == (100, 300)
    assert d.xywh == (10, 20, 100, 300)


def test_to_dict_is_json_serializable_and_uses_xywh():
    out = json.loads(json.dumps(_fd().to_dict()))
    assert out["frame_id"] == 7 and out["camera_id"] == "cam-01"
    assert out["frame_size"] == [1280, 720]
    assert out["detections"][0]["bbox_xywh"] == [10, 20, 100, 300]
    assert out["detections"][0]["class_id"] == 0


def test_to_array_layout_for_tracker():
    a = _fd().to_array()
    assert a.shape == (2, 6)
    np.testing.assert_allclose(a[0], [10, 20, 110, 320, 0.9, 0], rtol=1e-6)
    assert FrameDetections("c", 1, 0, 10, 10).to_array().shape == (0, 6)


def test_filter_and_mot_rows():
    fd = _fd()
    assert len(fd.filter(min_confidence=0.25)) == 1
    assert len(fd.filter(min_height=100)) == 1
    assert len(fd) == 2  # filter returns a copy
    assert fd.to_mot_rows()[0] == "7,-1,10.00,20.00,100.00,300.00,0.9000,-1,-1,-1"


# -------------------------------------------------------------- metrics
def test_iou_values():
    a = np.array([[0, 0, 10, 10]], float)
    b = np.array([[0, 0, 10, 10], [5, 0, 10, 10], [20, 20, 5, 5]], float)
    np.testing.assert_allclose(iou_xywh(a, b)[0], [1.0, 50 / 150, 0.0])


def _df(rows, cols=("frame", "id", "x", "y", "w", "h", "conf")):
    return pd.DataFrame(rows, columns=list(cols))


def test_matching_one_gt_one_prediction():
    gt = _df([[1, 1, 0, 0, 10, 10, 1]])
    pred = _df([[1, -1, 0, 0, 10, 10, 0.9], [1, -1, 1, 0, 10, 10, 0.8]])  # duplicate on same person
    m = match_detections(gt, pred)
    assert m.tp.tolist() == [True, False]  # higher confidence wins, duplicate is FP


def test_ap_perfect_and_partial():
    gt = _df([[1, 1, 0, 0, 10, 10, 1], [1, 2, 50, 50, 10, 10, 1]])
    perfect = _df([[1, -1, 0, 0, 10, 10, 0.9], [1, -1, 50, 50, 10, 10, 0.8]])
    assert evaluate_detections(gt, perfect)["AP50"] == pytest.approx(1.0)
    half = _df([[1, -1, 0, 0, 10, 10, 0.9]])
    assert average_precision(match_detections(gt, half), len(gt)) == pytest.approx(0.5)


# ------------------------------------------------- 2.1 / 2.4 (need weights)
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
def test_detector_returns_people_in_original_coordinates(synthetic_video):
    from person_detection.detector import DetectorConfig, PersonDetector

    det = PersonDetector(DetectorConfig(model=_weights(), device="cpu"))
    with VideoSource(synthetic_video, max_width=160) as src:  # downscaled input
        fd = det.detect(next(iter(src)))
    assert (fd.frame_width, fd.frame_height) == (320, 240)  # reported in original size
    assert all(d.class_id == 0 for d in fd.detections)
    assert all(0 <= d.x1 < d.x2 <= 320 and 0 <= d.y1 < d.y2 <= 240 for d in fd.detections)


@pytest.mark.skipif(_weights() is None, reason="ultralytics or yolo11n.pt not available")
def test_tracker_adapter_assigns_stable_id_to_static_box():
    from person_detection.tracker_adapter import PersonTracker

    yaml_path = ROOT.parent / "Task_1.3" / "botsort_noreid_90.yaml"
    trk = PersonTracker(yaml_path)
    img = np.zeros((240, 320, 3), np.uint8)
    ids = []
    for k in range(1, 6):
        fd = FrameDetections("c", k, 0, 320, 240, [Detection(100, 50, 140, 200, 0.9)])
        ids.append({t.track_id for t in trk.update(fd, img)})
    assert ids[-1] == ids[-2] and len(ids[-1]) == 1  # same person -> same id


@pytest.mark.skipif(_weights() is None, reason="ultralytics or yolo11n.pt not available")
def test_tracker_adapter_uses_low_confidence_boxes_to_keep_tracks():
    """The reason the detector outputs down to 0.10: a box in [0.10, 0.25) keeps an existing track."""
    from person_detection.tracker_adapter import PersonTracker

    trk = PersonTracker(ROOT.parent / "Task_1.3" / "botsort_noreid_90.yaml")
    img = np.zeros((240, 320, 3), np.uint8)
    for k in range(1, 4):  # establish the track with confident boxes
        last = trk.update(FrameDetections("c", k, 0, 320, 240, [Detection(100, 50, 140, 200, 0.9)]), img)
    tid = last[0].track_id
    # occlusion: the same person is now only detected with confidence 0.15
    out = trk.update(FrameDetections("c", 4, 0, 320, 240, [Detection(101, 50, 141, 200, 0.15)]), img)
    assert [t.track_id for t in out] == [tid]
