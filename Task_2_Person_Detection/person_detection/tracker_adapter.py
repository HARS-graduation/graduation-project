"""Detection -> tracker integration (Task 2.4).

Today (Tasks 1.3 / 3.1) detection and tracking run inside one call,
``YOLO.track(...)``. That couples the tracker to one specific Ultralytics
model and hides the detector's threshold inside the tracking call.

This adapter separates them:

    VideoSource --Frame--> PersonDetector --FrameDetections--> PersonTracker --> tracks

so the detector can be changed or tuned without touching the tracking code,
and the tracker can be fed from any detector that respects ``schema.py``.

It uses the **same BoT-SORT implementation and the same YAML** that Mahmoud
selected (``botsort_noreid_90.yaml``). ``scripts/check_equivalence.py`` verifies
that, with the same detections, this adapter gives the same track IDs and
boxes as ``YOLO.track``.

Output rows use the format of Rana's ``tracking_association.csv``
(frame, track_id, x, y, width, height, confidence).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Union

import numpy as np

from .schema import FrameDetections


@dataclass(frozen=True)
class Track:
    camera_id: str
    frame_id: int
    timestamp_ms: float
    track_id: int
    x: float
    y: float
    width: float
    height: float
    confidence: float
    class_id: int = 0

    def to_row(self) -> list:
        return [self.frame_id, self.track_id, self.x, self.y, self.width, self.height, self.confidence]


class PersonTracker:
    """Thin wrapper around Ultralytics' BoT-SORT / ByteTrack fed with our detections."""

    def __init__(self, tracker_yaml: Union[str, Path]):
        from ultralytics.trackers.track import TRACKER_MAP
        from ultralytics.utils import YAML, IterableSimpleNamespace

        cfg = IterableSimpleNamespace(**YAML.load(str(tracker_yaml)))
        if cfg.tracker_type not in TRACKER_MAP:
            raise ValueError(f"Unsupported tracker_type {cfg.tracker_type!r}")
        if getattr(cfg, "with_reid", False) and str(getattr(cfg, "model", "auto")) == "auto":
            # "model: auto" reads features from inside the YOLO detector network,
            # which a decoupled detector cannot provide. A dedicated ReID model
            # (e.g. "yolo26s-reid.onnx") works: it embeds the person crops itself.
            raise ValueError("with_reid with model 'auto' is not supported; set model to a ReID model, "
                             "e.g. yolo26s-reid.onnx")
        self.cfg = cfg
        # Built exactly like ultralytics.trackers.track.on_predict_start does it.
        # Note: in this Ultralytics version track_buffer is counted in frames.
        self.tracker = TRACKER_MAP[cfg.tracker_type](args=cfg)

    def reset(self) -> None:
        self.tracker.reset()

    def update(self, fd: FrameDetections, image: Optional[np.ndarray] = None) -> List[Track]:
        """Feed one frame of detections. ``image`` (BGR) is needed for BoT-SORT's camera-motion compensation."""
        from ultralytics.engine.results import Boxes

        det = Boxes(fd.to_array(), (fd.frame_height, fd.frame_width)).numpy()
        out = self.tracker.update(det, image)
        tracks: List[Track] = []
        W, H = float(fd.frame_width), float(fd.frame_height)
        for x1, y1, x2, y2, tid, score, cls, _idx in out:
            # The tracker returns Kalman-filtered boxes that can extend past the
            # image border; clip them like YOLO.track does (needed for overlays too).
            x1, x2 = min(max(x1, 0.0), W), min(max(x2, 0.0), W)
            y1, y2 = min(max(y1, 0.0), H), min(max(y2, 0.0), H)
            tracks.append(Track(
                fd.camera_id, fd.frame_id, fd.timestamp_ms, int(tid),
                float(x1), float(y1), float(x2 - x1), float(y2 - y1), float(score), int(cls),
            ))
        return tracks
