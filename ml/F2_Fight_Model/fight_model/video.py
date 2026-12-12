"""Video decoding and temporal sampling (Task F2.2).

Frames are converted to RGB and resized to the quality resolution *while decoding*, so a
1080p clip never sits in memory at full size and every clip leaves this module at the
same resolution.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, List, Optional, Sequence, Tuple

import cv2
import numpy as np

DEFAULT_FPS = 30.0


class ClipReadError(RuntimeError):
    """The video cannot be opened or contains no decodable frame."""


@dataclass
class VideoInfo:
    path: str
    width: int
    height: int
    fps: float
    fps_reported: bool
    """False when the container gave no usable FPS and ``DEFAULT_FPS`` was used."""
    frames_reported: int
    """Frame count from the container header (can be wrong for AVI files)."""
    border_box: Optional[Tuple[int, int, int, int]] = None
    """Content box inside black bars, when ``decode_clip(crop_borders=True)`` found bars."""


def probe(path: str) -> VideoInfo:
    cap = cv2.VideoCapture(str(path))
    try:
        if not cap.isOpened():
            raise ClipReadError(f"cannot open video: {path}")
        fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
        ok = 1.0 < fps < 241.0
        return VideoInfo(str(path), int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
                         int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),
                         fps if ok else DEFAULT_FPS, ok,
                         int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0))
    finally:
        cap.release()


def to_rgb(frame: np.ndarray) -> np.ndarray:
    if frame.ndim == 2:
        return cv2.cvtColor(frame, cv2.COLOR_GRAY2RGB)
    if frame.shape[2] == 4:
        return cv2.cvtColor(frame, cv2.COLOR_BGRA2RGB)
    if frame.shape[2] == 1:
        return cv2.cvtColor(frame, cv2.COLOR_GRAY2RGB)
    return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)


def resize_short_side(frame: np.ndarray, short_side: int) -> np.ndarray:
    """Resize keeping the aspect ratio so that min(h, w) == short_side.

    INTER_AREA when shrinking (avoids aliasing), INTER_LINEAR when enlarging.
    """
    h, w = frame.shape[:2]
    if min(h, w) == short_side:
        return frame
    scale = short_side / min(h, w)
    nh, nw = max(short_side, round(h * scale)), max(short_side, round(w * scale))
    if h <= w:
        nh = short_side
    else:
        nw = short_side
    interp = cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR
    return cv2.resize(frame, (nw, nh), interpolation=interp)


def crop_box(frame: np.ndarray, roi: Optional[Tuple[int, int, int, int]]) -> np.ndarray:
    """Cut ``roi`` = (x1, y1, x2, y2) in original pixels; clipped to the frame."""
    if roi is None:
        return frame
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = (int(v) for v in roi)
    x1, y1, x2, y2 = max(0, x1), max(0, y1), min(w, x2), min(h, y2)
    if x2 - x1 < 2 or y2 - y1 < 2:
        raise ValueError(f"empty ROI {roi} for a {w}x{h} frame")
    return frame[y1:y2, x1:x2]


def decode_clip(path: str, quality_short_side: int, max_seconds: float = 12.0,
                roi: Optional[Tuple[int, int, int, int]] = None,
                crop_borders: bool = False) -> Tuple[np.ndarray, VideoInfo]:
    """Decode every frame of a short clip as RGB uint8 at the quality resolution.

    ``roi`` (x1, y1, x2, y2, original pixels): cut this region from the full-resolution
    frame first, then resize it to the quality side (person-centred input, see roi.py).
    ``crop_borders``: when no ``roi`` is given, cut static black bars first (borders.py);
    the box used is stored in ``info.border_box``.
    Returns ``(frames[T, H, W, 3], info)``. The real frame count is ``len(frames)``;
    the header count is not trusted. Corrupt frames in the middle are skipped.
    """
    info = probe(path)
    if roi is None and crop_borders:
        from .borders import detect_black_borders
        roi = detect_black_borders(path)
        info.border_box = roi
    max_frames = int(round(max_seconds * info.fps)) + 1
    cap = cv2.VideoCapture(str(path))
    frames: List[np.ndarray] = []
    misses = 0
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                # OpenCV returns False both at the end and on a bad frame; allow a few retries
                misses += 1
                if misses > 2:
                    break
                continue
            misses = 0
            if frame is None or frame.size == 0:
                continue
            frames.append(resize_short_side(to_rgb(crop_box(frame, roi)), quality_short_side))
            if len(frames) > max_frames:
                raise ClipReadError(
                    f"{path}: longer than {max_seconds} s; use iter_windows() for long videos")
    finally:
        cap.release()
    if not frames:
        raise ClipReadError(f"no decodable frame in {path}")
    # all frames must share one size (a stream can change size mid-way)
    h, w = frames[0].shape[:2]
    frames = [f if f.shape[:2] == (h, w) else cv2.resize(f, (w, h)) for f in frames]
    return np.stack(frames), info


def sample_indices(n_total: int, num_frames: int, sampling: str = "uniform",
                   frame_stride: int = 1, train: bool = False,
                   rng: Optional[np.random.Generator] = None,
                   eval_views: int = 1) -> List[np.ndarray]:
    """Frame indices to feed the model; one array per view.

    uniform: the clip is split into ``num_frames`` equal segments and one frame is taken
    per segment (random position when training, middle when evaluating), so the whole
    clip is always covered.
    stride: ``num_frames`` frames every ``frame_stride`` frames; random start when
    training, ``eval_views`` evenly spaced starts when evaluating.
    Clips shorter than needed repeat their last frame (never index past the end).
    """
    if n_total < 1:
        raise ValueError("n_total must be >= 1")
    if train and rng is None:
        rng = np.random.default_rng()

    if sampling == "uniform":
        edges = np.linspace(0, n_total, num_frames + 1)
        if train:
            pos = edges[:-1] + rng.random(num_frames) * (edges[1:] - edges[:-1])
        else:
            pos = (edges[:-1] + edges[1:]) / 2
        idx = np.clip(np.floor(pos).astype(int), 0, n_total - 1)
        return [idx]

    if sampling == "stride":
        span = (num_frames - 1) * frame_stride + 1
        free = max(0, n_total - span)
        if train:
            starts = [int(rng.integers(0, free + 1))]
        elif eval_views == 1:
            starts = [free // 2]
        else:
            starts = [int(round(s)) for s in np.linspace(0, free, eval_views)]
        base = np.arange(num_frames) * frame_stride
        return [np.clip(s + base, 0, n_total - 1) for s in starts]

    raise ValueError(f"unknown sampling {sampling!r}")


@dataclass
class Window:
    start_s: float
    end_s: float
    frames: np.ndarray  # [T, H, W, 3] RGB uint8 at quality resolution, every frame of the window
    first_frame_id: int = 1          # 1-based id of frames[0] (same numbering as tracking.jsonl)
    full_jpeg: Optional[List[bytes]] = None
    """Full-resolution frames as JPEG (only with ``keep_full=True``), for ROI crops."""
    full_size: Optional[Tuple[int, int]] = None  # (width, height) of the original frames

    def decode_full(self, indices: Sequence[int]) -> dict:
        """Full-resolution BGR frames for the given window positions (decoded once)."""
        if self.full_jpeg is None:
            raise ValueError("window has no full-resolution frames; use iter_windows(keep_full=True)")
        return {int(i): cv2.imdecode(np.frombuffer(self.full_jpeg[int(i)], np.uint8), cv2.IMREAD_COLOR)
                for i in indices}

    def crop(self, roi: Tuple[int, int, int, int], quality_short_side: int) -> np.ndarray:
        """Frames of this window cut to ``roi`` from the full-resolution copies."""
        if self.full_jpeg is None:
            raise ValueError("window has no full-resolution frames; use iter_windows(keep_full=True)")
        out = []
        for b in self.full_jpeg:
            f = cv2.imdecode(np.frombuffer(b, np.uint8), cv2.IMREAD_COLOR)
            out.append(resize_short_side(to_rgb(crop_box(f, roi)), quality_short_side))
        return np.stack(out)


FULL_JPEG_QUALITY = 92


def iter_windows(path: str, quality_short_side: int, window_s: float = 5.0,
                 stride_s: float = 1.0, keep_full: bool = False) -> Iterator[Window]:
    """Sliding windows over a long video or stream (F1.1: 5 s window, 1 s stride).

    Keeps only one window of frames in memory. Times come from the frame number and the
    FPS, so they are exact and reproducible for files. If at least half a stride of frames
    at the end is not covered, one more window ending at the last frame is added. A video
    shorter than one window gives a single (shorter) window.

    ``keep_full=True`` also keeps every frame at full resolution, JPEG-compressed
    (~0.2–0.4 MB per 1080p frame, ~30–60 MB per 5 s window instead of ~900 MB raw), so person
    ROIs can be cut at full quality with ``Window.crop``.
    """
    info = probe(path)
    fps = info.fps
    win = max(1, int(round(window_s * fps)))
    step = max(1, int(round(stride_s * fps)))
    buf: deque = deque(maxlen=win)
    full: deque = deque(maxlen=win)
    size: Optional[Tuple[int, int]] = None
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise ClipReadError(f"cannot open video: {path}")
    n = 0               # frames read so far
    next_emit = win     # emit when n reaches this
    last_emitted_end = 0
    try:
        while True:
            ok, frame = cap.read()
            if not ok or frame is None:
                break
            buf.append(resize_short_side(to_rgb(frame), quality_short_side))
            if keep_full:
                size = (frame.shape[1], frame.shape[0])
                full.append(cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, FULL_JPEG_QUALITY])[1].tobytes())
            n += 1
            if n == next_emit:
                yield Window((n - len(buf)) / fps, n / fps, np.stack(buf), n - len(buf) + 1,
                             list(full) if keep_full else None, size)
                last_emitted_end = n
                next_emit += step
    finally:
        cap.release()
    if n == 0:
        raise ClipReadError(f"no decodable frame in {path}")
    if last_emitted_end == 0 or n - last_emitted_end >= max(1, step // 2):
        yield Window((n - len(buf)) / fps, n / fps, np.stack(buf), n - len(buf) + 1,
                     list(full) if keep_full else None, size)


def take(frames: np.ndarray, indices: Sequence[int]) -> np.ndarray:
    return frames[np.asarray(indices)]
