"""Save a picture of what the model sees for one clip (Task F2.2).

Row 1: evaluation input. Rows 2-4: three random training inputs (crop, flip, degradation).
Example:
  python scripts/preview_clip.py --video /content/RWF-2000/RWF-2000/val/Fight/xyz.avi --out preview.jpg
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fight_model.config import get_config  # noqa: E402
from fight_model.transforms import spatial_pipeline  # noqa: E402
from fight_model.video import decode_clip, sample_indices  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--video", required=True)
    ap.add_argument("--out", default="preview.jpg")
    ap.add_argument("--preset", default="default")
    ap.add_argument("--frames", type=int, default=8, help="frames per row")
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()

    cfg = get_config(a.preset, eval_crops=1)
    frames, info = decode_clip(a.video, cfg.quality_short_side, cfg.max_clip_seconds)
    rows = []
    rng = np.random.default_rng(a.seed)
    for k in range(4):
        train = k > 0
        idx = sample_indices(len(frames), cfg.num_frames, cfg.sampling, cfg.frame_stride,
                             train=train, rng=rng)[0]
        clip = spatial_pipeline(frames[idx], cfg, train, rng)
        pick = np.linspace(0, len(clip) - 1, a.frames).round().astype(int)
        rows.append(np.concatenate([clip[i] for i in pick], axis=1))
    grid = np.concatenate(rows, axis=0)
    cv2.imwrite(a.out, cv2.cvtColor(grid, cv2.COLOR_RGB2BGR))
    print(f"{a.video}: {info.width}x{info.height} @ {info.fps:.1f} fps, {len(frames)} frames -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
