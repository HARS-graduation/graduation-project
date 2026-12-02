"""Settings that adapt to the video (Task 2.5).

The defaults were chosen on palace (1280x720, 30 FPS). Two of them depend on the
video itself, so they are converted per video instead of being fixed numbers:

- **Detector input size.** The detector shrinks every frame to ``imgsz``. palace
  at 640 is a 2x shrink. A 1920-wide camera at 640 would be a 3x shrink, and
  far-away people would get too small to detect. ``auto_imgsz`` keeps the shrink
  near 2x: 640 up to 1280 px wide, 960 for 1920, 1280 for 2560 and above
  (bigger is slower). For palace it gives 640, so the published results do not
  change.
- **How long a lost track is kept.** The tracker counts ``track_buffer`` in
  frames. The team value, 90 frames, is 3 s at 30 FPS but 6 s at 15 FPS and 1.5 s
  at 60 FPS. ``tracker_yaml_for`` writes a copy of the tracker YAML with the
  buffer converted from seconds (default 3 s) with the video's FPS. For palace
  it gives 90, so again nothing changes.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional, Tuple

import cv2

DEFAULT_TRACK_BUFFER_SEC = 3.0  # = the team's 90 frames at 30 FPS (Task 1.3)


def probe_video(source) -> Tuple[Optional[int], Optional[int], float]:
    """(width, height, fps) as decoded (after any rotation). FPS falls back to 25."""
    cap = cv2.VideoCapture(int(source) if str(source).isdigit() else source)
    if not cap.isOpened():
        raise IOError(f"Cannot open video source: {source!r}")
    ok, frame = cap.read()  # read one frame: header sizes can ignore rotation metadata
    fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)) or None
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) or None
    cap.release()
    if ok and frame is not None:
        h, w = frame.shape[:2]
    return w, h, (round(fps, 3) if 0 < fps <= 240 else 25.0)


def auto_imgsz(width: Optional[int], height: Optional[int] = None) -> int:
    """Detector input size for this video: about half the longest side, a multiple of 32, 640..1280."""
    side = max(width or 0, height or 0)
    if not side:
        return 640
    return int(min(1280, max(640, round(side / 2 / 32) * 32)))


def buffer_frames(seconds: float, fps: float) -> int:
    return max(1, int(round(seconds * fps)))


def tracker_yaml_for(base_yaml, seconds: float, fps: float, out_dir) -> Path:
    """Copy of ``base_yaml`` with ``track_buffer`` converted from seconds to frames for this FPS."""
    import yaml

    base_yaml, out_dir = Path(base_yaml), Path(out_dir)
    cfg = yaml.safe_load(open(base_yaml, encoding="utf-8"))
    cfg["track_buffer"] = buffer_frames(seconds, fps)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"tracker_{base_yaml.stem}_{seconds:g}s_at_{fps:g}fps.yaml"
    yaml.safe_dump(cfg, open(path, "w", encoding="utf-8"), sort_keys=False)
    return path
