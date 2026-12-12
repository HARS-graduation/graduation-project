"""One-time clip cache at the quality resolution (Task F2.2).

Decoding the original RWF-2000 files (up to 1080p) costs seconds per clip, every epoch.
The cache decodes each clip once with the same code as training (``decode_clip``: RGB,
short side 240) and stores it as a small H.264 file. Training then decodes the small file.

Side effect, on purpose: every cached clip has the same codec, bitrate setting and
resolution, so none of these can tell fight from non-fight clips.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import cv2
import numpy as np

from .video import decode_clip

CRF = 18  # visually near-lossless; the same for every clip


def _even(frames: np.ndarray) -> np.ndarray:
    """H.264 with yuv420p needs even width and height: drop one row/column if needed."""
    h, w = frames.shape[1:3]
    return frames[:, : h - h % 2, : w - w % 2]


def write_video(frames: np.ndarray, out_path: str, fps: float) -> str:
    """Write RGB uint8 ``[T, H, W, 3]``. Uses ffmpeg/libx264 if present, else OpenCV mp4v."""
    frames = np.ascontiguousarray(_even(frames))
    T, h, w, _ = frames.shape
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    if shutil.which("ffmpeg"):
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
               "-s", f"{w}x{h}", "-r", f"{fps:.6f}", "-i", "-", "-an", "-c:v", "libx264",
               "-preset", "veryfast", "-crf", str(CRF), "-pix_fmt", "yuv420p", str(out)]
        proc = subprocess.run(cmd, input=frames.tobytes(), capture_output=True)
        if proc.returncode == 0:
            return "libx264"
    vw = cv2.VideoWriter(str(out), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    if not vw.isOpened():
        raise RuntimeError(f"cannot write {out}")
    for f in frames:
        vw.write(cv2.cvtColor(f, cv2.COLOR_RGB2BGR))
    vw.release()
    return "mp4v"


def cache_clip(src: str, dst: str, quality_short_side: int = 240,
               max_seconds: float = 12.0, roi=None, crop_borders: bool = True) -> dict:
    """Decode ``src`` once and write the quality-resolution copy to ``dst``.

    Returns facts about the original file (kept in the cached CSV so the shortcut check
    can still compare against the original resolution).
    """
    frames, info = decode_clip(src, quality_short_side, max_seconds, roi=roi,
                               crop_borders=crop_borders)
    codec = write_video(frames, dst, info.fps)
    bb = info.border_box
    return {"orig_width": info.width, "orig_height": info.height, "orig_fps": round(info.fps, 3),
            "orig_frames": len(frames), "cache_codec": codec,
            "border_box": " ".join(map(str, bb)) if bb else ""}
