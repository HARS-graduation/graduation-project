"""Task 2.4 check: does the decoupled pipeline reproduce ``YOLO.track``?

Runs the video twice:
  A) the current way (Tasks 1.3 / 3.1): model.track(..., tracker=botsort_noreid_90.yaml, conf=0.25)
  B) our way: PersonDetector(conf=0.25) -> PersonTracker(same yaml)

and compares, frame by frame, the set of (track_id, box). If the integration
is correct, the two outputs are identical (up to float rounding).

Usage:
  python scripts/check_equivalence.py --video palace.mp4 --model yolo11m.pt --out results/equivalence
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DEFAULT_TRACKER = ROOT.parent / "Task_1.3" / "botsort_noreid_90.yaml"

from person_detection import VideoSource  # noqa: E402
from person_detection.detector import DetectorConfig, PersonDetector  # noqa: E402
from person_detection.tracker_adapter import PersonTracker  # noqa: E402

COLS = ["frame", "id", "x", "y", "w", "h", "conf"]


def run_ultralytics_track(video, model, tracker, conf, imgsz, device):
    from ultralytics import YOLO

    m = YOLO(model)
    rows = []
    for fid, r in enumerate(m.track(source=video, tracker=str(tracker), classes=[0], conf=conf, imgsz=imgsz,
                                    persist=True, stream=True, device=device, verbose=False), start=1):
        if r.boxes is None or r.boxes.id is None:
            continue
        for (x1, y1, x2, y2), tid, s in zip(r.boxes.xyxy.cpu().numpy(), r.boxes.id.cpu().numpy(),
                                             r.boxes.conf.cpu().numpy()):
            rows.append([fid, int(tid), x1, y1, x2 - x1, y2 - y1, float(s)])
    return pd.DataFrame(rows, columns=COLS)


def run_decoupled(video, model, tracker, conf, imgsz, device):
    det = PersonDetector(DetectorConfig(model=model, conf=conf, imgsz=imgsz, device=device))
    trk = PersonTracker(tracker)
    rows = []
    with VideoSource(video) as src:
        for frame in src:
            fd = det.detect(frame)
            for t in trk.update(fd, frame.image):
                rows.append(t.to_row())
    return pd.DataFrame(rows, columns=COLS)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--model", default="yolo11m.pt")
    ap.add_argument("--tracker", default=str(DEFAULT_TRACKER))
    ap.add_argument("--conf", type=float, default=0.25)
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--device", default=None)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    a = run_ultralytics_track(args.video, args.model, args.tracker, args.conf, args.imgsz, args.device)
    b = run_decoupled(args.video, args.model, args.tracker, args.conf, args.imgsz, args.device)
    a.to_csv(out / "A_yolo_track.csv", index=False)
    b.to_csv(out / "B_decoupled.csv", index=False)

    key = ["frame", "id"]
    merged = a.merge(b, on=key, how="outer", suffixes=("_a", "_b"), indicator=True)
    only_a = int((merged["_merge"] == "left_only").sum())
    only_b = int((merged["_merge"] == "right_only").sum())
    both = merged[merged["_merge"] == "both"]
    max_box_diff = float(np.abs(both[["x_a", "y_a", "w_a", "h_a"]].to_numpy()
                                - both[["x_b", "y_b", "w_b", "h_b"]].to_numpy()).max()) if len(both) else 0.0
    report = {
        "model": args.model, "tracker": Path(args.tracker).name, "conf": args.conf,
        "rows_A": len(a), "rows_B": len(b), "matched_rows": len(both),
        "only_in_A": only_a, "only_in_B": only_b,
        "max_box_diff_px": round(max_box_diff, 4),
        "unique_ids_A": int(a.id.nunique()), "unique_ids_B": int(b.id.nunique()),
        "identical": only_a == 0 and only_b == 0 and max_box_diff < 0.5,
    }
    json.dump(report, open(out / "equivalence.json", "w"), indent=2)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
