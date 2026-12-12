"""Black border (letterbox / pillarbox) removal (Task F2.2).

Why: in Mahmoud's F1.5 features, the black-border measure alone separates the classes on
RWF-2000 val (AUC 0.30, i.e. gap 0.20): 49 % of non-fight clips have black bars vs 29 % of
fight clips. Bars carry no information about fighting, so they are cut off before anything
else, like the resolution.

A row (or column) counts as a bar when it is dark AND flat in **every** sampled frame
(mean below ``dark``, standard deviation below ``flat``). Requiring "flat" keeps dark night
scenes, which are noisy, from being cut; requiring "every frame" keeps a passing dark
object from being cut. Bars thinner than ``min_frac`` are ignored, and nothing is cut if
less than ``min_keep`` of the frame would remain (very dark clip: better keep it whole).
"""
from __future__ import annotations

from typing import List, Optional, Sequence, Tuple

import cv2
import numpy as np

Box = Tuple[int, int, int, int]


DARK_SHARE = 0.90
"""A row is also a bar when at least this share of its pixels is dark: bars that carry a
small timestamp or caption (found in RWF-2000: a top bar with '2012' written in it)."""


def _bar_flags(gray: np.ndarray, axis: int, dark: float, flat: float) -> np.ndarray:
    """True for each row (axis=1) or column (axis=0) that is a black bar: dark and flat,
    or almost all dark pixels with a little text. A noisy night scene is neither
    (e.g. mean 14, sd 9: only ~87 % of its pixels are below 24).
    The 0.90 share leaves room for a caption of about a tenth of the row."""
    flat_dark = (gray.mean(axis=axis) < dark) & (gray.std(axis=axis) < flat)
    mostly_dark = (gray < dark).mean(axis=axis) >= DARK_SHARE
    return flat_dark | mostly_dark


def _leading(flags: np.ndarray) -> int:
    """Number of True values at the start of ``flags``."""
    idx = np.flatnonzero(~flags)
    return int(idx[0]) if idx.size else len(flags)


def content_box(frames: Sequence[np.ndarray], dark: float = 24.0, flat: float = 6.0,
                min_frac: float = 0.02, min_keep: float = 0.5) -> Optional[Box]:
    """Box (x1, y1, x2, y2) of the picture inside black bars, or None if there are no bars.

    ``frames``: a few frames of the same clip (BGR or RGB uint8), all the same size.
    """
    if not frames:
        return None
    h, w = frames[0].shape[:2]
    rows = np.ones(h, bool)
    cols = np.ones(w, bool)
    for f in frames:
        g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY) if f.ndim == 3 else f
        g = g.astype(np.float32)
        rows &= _bar_flags(g, 1, dark, flat)
        cols &= _bar_flags(g, 0, dark, flat)
    top, bottom = _leading(rows), _leading(rows[::-1])
    left, right = _leading(cols), _leading(cols[::-1])
    # ignore hairlines (encoder edge artefacts)
    top = top if top >= min_frac * h else 0
    bottom = bottom if bottom >= min_frac * h else 0
    left = left if left >= min_frac * w else 0
    right = right if right >= min_frac * w else 0
    if top == bottom == left == right == 0:
        return None
    x1, y1, x2, y2 = left, top, w - right, h - bottom
    if (x2 - x1) < min_keep * w or (y2 - y1) < min_keep * h:
        return None  # almost everything is dark: probably a dark scene, keep it whole
    return x1, y1, x2, y2


def sample_frames(path: str, n: int = 12, max_scan: int = 600) -> List[np.ndarray]:
    """``n`` frames spread over the first ``max_scan`` frames of a video (BGR, full size)."""
    cap = cv2.VideoCapture(str(path))
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    total = min(total, max_scan) if total > 0 else max_scan
    want = set(np.linspace(0, max(0, total - 1), n).round().astype(int).tolist())
    out, i = [], 0
    try:
        while i < total:
            ok, f = cap.read()
            if not ok:
                break
            if i in want:
                out.append(f)
            i += 1
    finally:
        cap.release()
    return out


def detect_black_borders(path: str, **kw) -> Optional[Box]:
    """Content box of a video file (see ``content_box``); None when there are no bars."""
    return content_box(sample_frames(path), **kw)


def dark_border_fraction(frame: np.ndarray, dark: float = 24.0, flat: float = 6.0) -> float:
    """Share of the frame area taken by black bars, for the shortcut check (one frame)."""
    h, w = frame.shape[:2]
    g = cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY).astype(np.float32) if frame.ndim == 3 else frame
    rows, cols = _bar_flags(g, 1, dark, flat), _bar_flags(g, 0, dark, flat)
    t, b = _leading(rows), _leading(rows[::-1])
    l, r = _leading(cols), _leading(cols[::-1])
    inner = max(0, w - l - r) * max(0, h - t - b)
    return float(1 - inner / (w * h))
