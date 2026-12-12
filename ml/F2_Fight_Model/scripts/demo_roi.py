"""See the person-ROI input on a real video (Task F2.2 demo).

Input: a video and the tracking output of the same video (tracking.jsonl from
ml/Task_2_Person_Detection/scripts/run_pipeline.py). For every 5 s window (1 s stride)
it prints the groups of close people and saves one picture per window:
top = middle frame with the ROI boxes, bottom = what the model receives from each ROI.

Example (files from the repo):
  python scripts/demo_roi.py --video palace.mp4 --tracks final_tracking_output.jsonl --out demo_roi
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fight_model.config import get_config  # noqa: E402
from fight_model.data import ClipLoader  # noqa: E402
from fight_model.roi import (RoiConfig, find_groups, frames_in_window, load_tracking_jsonl,  # noqa: E402
                             scale_box, window_inputs)
from fight_model.video import iter_windows, probe  # noqa: E402

COLORS = [(0, 255, 255), (255, 0, 255), (0, 255, 0), (255, 128, 0)]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--video", required=True)
    ap.add_argument("--tracks", required=True, help="tracking.jsonl of the same video")
    ap.add_argument("--out", default="demo_roi")
    ap.add_argument("--fallback", choices=["skip", "people", "full"], default="skip")
    ap.add_argument("--near-factor", type=float, default=RoiConfig.near_factor)
    a = ap.parse_args()

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    cfg = get_config(eval_crops=1)
    loader = ClipLoader(cfg)
    roi_cfg = RoiConfig(near_factor=a.near_factor)
    tracks = load_tracking_jsonl(a.tracks)
    info = probe(a.video)
    print(f"video {info.width}x{info.height} @ {info.fps:.1f} fps; tracking {len(tracks)} frames "
          f"at {tracks[0].width}x{tracks[0].height}")
    summary, t0 = [], time.time()
    for k, w in enumerate(iter_windows(a.video, cfg.quality_short_side, keep_full=True)):
        in_win = frames_in_window(tracks, w.start_s, w.end_s, info.fps)
        groups = find_groups(in_win, roi_cfg)
        inputs = window_inputs(w, tracks, info.fps, loader, roi_cfg, a.fallback)
        tsize = (tracks[0].width, tracks[0].height)
        boxes = [scale_box(g.box, tsize, w.full_size) for g in groups]
        print(f"{w.start_s:4.1f}-{w.end_s:4.1f} s: {len(groups)} group(s) "
              + "; ".join(f"ids {list(g.track_ids)} box {b}" for g, b in zip(groups, boxes)))
        summary.append({"start_s": w.start_s, "end_s": w.end_s,
                        "groups": [dict(g.to_dict(), box_video=list(b)) for g, b in zip(groups, boxes)]})

        mid = len(w.full_jpeg) // 2
        frame = cv2.imdecode(np.frombuffer(w.full_jpeg[mid], np.uint8), cv2.IMREAD_COLOR)
        for i, b in enumerate(boxes):
            cv2.rectangle(frame, b[:2], b[2:], COLORS[i % 4], max(2, frame.shape[1] // 300))
        top = cv2.resize(frame, (960, int(960 * frame.shape[0] / frame.shape[1])))
        tiles = []
        for _, x in inputs:  # undo the normalization to show the model input (middle frame)
            x = x if x.ndim == 4 else x[0]
            img = x[:, x.shape[1] // 2].transpose(1, 2, 0) * np.array(cfg.std) + np.array(cfg.mean)
            tiles.append(cv2.cvtColor((np.clip(img, 0, 1) * 255).astype(np.uint8), cv2.COLOR_RGB2BGR))
        if tiles:
            strip = np.hstack(tiles)
            strip = cv2.resize(strip, (960, int(960 * strip.shape[0] / strip.shape[1])))
            top = np.vstack([top, strip])
        cv2.imwrite(str(out / f"window_{k:03d}_{w.start_s:05.1f}s.jpg"), top)
    (out / "groups.json").write_text(json.dumps(summary, indent=2))
    print(f"{len(summary)} windows in {time.time() - t0:.1f} s -> {out}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
