import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def write_video(path: Path, width: int, height: int, n_frames: int, fps: float = 30.0,
                gray: bool = False, seed: int = 0) -> Path:
    """Synthetic clip: noisy background + a square moving left to right.

    Frame i has its index written into the top-left pixel block (value i % 256) so
    tests can check which source frames were sampled.
    """
    rng = np.random.default_rng(seed)
    bg = rng.integers(40, 200, size=(height, width, 3), dtype=np.uint8)
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), fps,
                        (width, height), not gray)
    assert w.isOpened()
    s = max(8, min(width, height) // 5)
    for i in range(n_frames):
        f = bg.copy()
        x = int((width - s) * i / max(1, n_frames - 1))
        y = (height - s) // 2
        f[y:y + s, x:x + s] = (255, 0, 0)
        f[:16, :16] = i % 256
        w.write(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY) if gray else f)
    w.release()
    return path


@pytest.fixture
def make_video(tmp_path):
    def _make(name="clip.avi", width=320, height=240, n_frames=150, fps=30.0, gray=False, seed=0):
        return write_video(tmp_path / name, width, height, n_frames, fps, gray, seed)
    return _make
