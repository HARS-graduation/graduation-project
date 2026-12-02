"""Tests for settings that adapt to each video (person_detection/adaptive.py)."""
from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
TEAM_YAML = ROOT.parent / "Task_1.3" / "botsort_noreid_90.yaml"

from person_detection.adaptive import auto_imgsz, buffer_frames, probe_video, tracker_yaml_for  # noqa: E402


@pytest.mark.parametrize("w, h, expected", [
    (1280, 720, 640),    # palace: unchanged, published results stay valid
    (848, 464, 640), (320, 180, 640),
    (1920, 1080, 960),
    (1080, 1920, 960),   # vertical phone video: longest side counts
    (2560, 1440, 1280), (3840, 2160, 1280),
    (None, None, 640),
])
def test_auto_imgsz(w, h, expected):
    assert auto_imgsz(w, h) == expected
    assert expected % 32 == 0


@pytest.mark.parametrize("fps, frames", [(30, 90), (25, 75), (15, 45), (60, 180), (10, 30)])
def test_buffer_is_three_seconds_at_any_fps(fps, frames):
    assert buffer_frames(3.0, fps) == frames


def test_tracker_yaml_copy_changes_only_the_buffer(tmp_path):
    p = tracker_yaml_for(TEAM_YAML, 3.0, 15.0, tmp_path)
    new, old = yaml.safe_load(open(p)), yaml.safe_load(open(TEAM_YAML))
    assert new["track_buffer"] == 45
    assert {k: v for k, v in new.items() if k != "track_buffer"} == {k: v for k, v in old.items() if k != "track_buffer"}
    assert yaml.safe_load(open(tracker_yaml_for(TEAM_YAML, 3.0, 30.0, tmp_path)))["track_buffer"] == old["track_buffer"]


def test_probe_video_reads_size_and_fps(tmp_path):
    path = tmp_path / "v.avi"
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 15, (200, 120))
    for _ in range(3):
        w.write(np.zeros((120, 200, 3), np.uint8))
    w.release()
    assert probe_video(str(path)) == (200, 120, 15.0)


def test_probe_video_missing_file(tmp_path):
    with pytest.raises(IOError):
        probe_video(str(tmp_path / "nope.mp4"))
