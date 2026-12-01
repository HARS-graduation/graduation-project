"""Output contract of the person detection module (Task 2.3).

This file is the single source of truth for what the detector hands to the
tracker (Task 3.4) and, indirectly, to the backend (Tasks 4.1 / 4.3).

Conventions (kept identical to the rest of the repo, see Tasks 1.2, 1.3, 3.1):
- ``frame_id`` starts from 1, like the MOT ground truth (``gt.txt``).
- Boxes are in **pixel coordinates of the original frame** (not the resized
  network input), so they can be compared with the GT and drawn directly on
  the video in the frontend.
- The internal box format is ``x1, y1, x2, y2`` (what trackers consume).
  ``xywh`` (top-left + size) is derived for MOT files and the JSON output,
  matching Rana's ``tracking_association.csv``.
- ``class_id`` is the COCO id. Person = 0.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

import numpy as np

PERSON_CLASS_ID = 0


@dataclass(frozen=True)
class Detection:
    """One person box in one frame."""

    x1: float
    y1: float
    x2: float
    y2: float
    confidence: float
    class_id: int = PERSON_CLASS_ID

    @property
    def width(self) -> float:
        return self.x2 - self.x1

    @property
    def height(self) -> float:
        return self.y2 - self.y1

    @property
    def xywh(self) -> tuple:
        """Top-left x, top-left y, width, height (MOT / JSON format)."""
        return (self.x1, self.y1, self.width, self.height)

    def to_dict(self) -> dict:
        x, y, w, h = self.xywh
        return {
            "bbox_xywh": [round(x, 2), round(y, 2), round(w, 2), round(h, 2)],
            "confidence": round(float(self.confidence), 4),
            "class_id": int(self.class_id),
        }


@dataclass
class FrameDetections:
    """All detections of one frame, plus the metadata the backend needs."""

    camera_id: str
    frame_id: int  # 1-based
    timestamp_ms: float  # position in the video / stream, in milliseconds
    frame_width: int
    frame_height: int
    detections: List[Detection] = field(default_factory=list)
    wallclock_utc: Optional[str] = None  # ISO-8601, only meaningful for live streams
    inference_ms: Optional[float] = None

    def __len__(self) -> int:
        return len(self.detections)

    def filter(self, min_confidence: float = 0.0, min_height: float = 0.0) -> "FrameDetections":
        """Return a copy keeping only boxes above the given confidence / height."""
        kept = [d for d in self.detections if d.confidence >= min_confidence and d.height >= min_height]
        return FrameDetections(
            self.camera_id, self.frame_id, self.timestamp_ms, self.frame_width, self.frame_height,
            kept, self.wallclock_utc, self.inference_ms,
        )

    def to_array(self) -> np.ndarray:
        """``(N, 6)`` array ``[x1, y1, x2, y2, conf, cls]``: the layout trackers expect."""
        if not self.detections:
            return np.zeros((0, 6), dtype=np.float32)
        return np.array(
            [[d.x1, d.y1, d.x2, d.y2, d.confidence, d.class_id] for d in self.detections],
            dtype=np.float32,
        )

    def to_dict(self) -> dict:
        out = {
            "camera_id": self.camera_id,
            "frame_id": int(self.frame_id),
            "timestamp_ms": round(float(self.timestamp_ms), 2),
            "frame_size": [int(self.frame_width), int(self.frame_height)],
            "detections": [d.to_dict() for d in self.detections],
        }
        if self.wallclock_utc is not None:
            out["wallclock_utc"] = self.wallclock_utc
        if self.inference_ms is not None:
            out["inference_ms"] = round(float(self.inference_ms), 2)
        return out

    def to_mot_rows(self) -> List[str]:
        """MOT detection rows: ``frame,-1,x,y,w,h,conf,-1,-1,-1`` (id is -1: no tracking yet)."""
        rows = []
        for d in self.detections:
            x, y, w, h = d.xywh
            rows.append(f"{self.frame_id},-1,{x:.2f},{y:.2f},{w:.2f},{h:.2f},{d.confidence:.4f},-1,-1,-1")
        return rows
