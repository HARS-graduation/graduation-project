"""Task 2.4 experiment: which detector output threshold should feed the tracker?

The tracker config (botsort_noreid_90.yaml) has track_low_thresh = 0.10 and
track_high_thresh = 0.25. The baseline detector call uses conf = 0.25, so
detections in [0.10, 0.25) never reach BoT-SORT's second association step.

This script keeps the tracker and its YAML unchanged and only varies the
detector output threshold. The detector runs once (conf = 0.01, cached); each
setting then filters the cached boxes and re-runs the tracker on the frames.

Evaluation = Task 1.3 rules: motmetrics, IoU 0.5, predictions shorter than
80 px removed.

Usage:
  python scripts/threshold_experiment.py --video palace.mp4 --gt palace/gt/gt.txt \
      --model yolo11m.pt --out results/threshold_experiment
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DEFAULT_TRACKER = ROOT.parent / "Task_1.3" / "botsort_noreid_90.yaml"

from person_detection import VideoSource  # noqa: E402
from person_detection.detector import DetectorConfig, PersonDetector  # noqa: E402
from person_detection.metrics import load_mot  # noqa: E402
from person_detection.track_metrics import evaluate_tracks  # noqa: E402
from person_detection.tracker_adapter import PersonTracker  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--gt", required=True)
    ap.add_argument("--model", default="yolo11m.pt")
    ap.add_argument("--tracker", default=str(DEFAULT_TRACKER))
    ap.add_argument("--thresholds", type=float, nargs="+", default=[0.25, 0.20, 0.15, 0.10])
    ap.add_argument("--min-height", type=float, default=80.0)
    ap.add_argument("--device", default=None)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    # 1) detect once, keep everything >= 0.01
    det = PersonDetector(DetectorConfig(model=args.model, conf=0.01, device=args.device))
    cache = []
    with VideoSource(args.video) as src:
        for frame in src:
            cache.append(det.detect(frame))

    gt = load_mot(args.gt, min_height=args.min_height)
    rows = []
    for thr in args.thresholds:
        trk = PersonTracker(args.tracker)
        recs = []
        with VideoSource(args.video) as src:
            for frame, fd in zip(src, cache):
                assert frame.frame_id == fd.frame_id
                for t in trk.update(fd.filter(min_confidence=thr), frame.image):
                    recs.append(t.to_row())
        pred = pd.DataFrame(recs, columns=["frame", "id", "x", "y", "w", "h", "conf"])
        pred.to_csv(out / f"tracks_conf{thr:.2f}.csv", index=False)
        pred_f = pred[pred.h >= args.min_height]
        m = evaluate_tracks(gt, pred_f)
        m = {"detector_conf": thr, **m, "unique_ids": int(pred_f.id.nunique())}
        rows.append(m)
        print(m, flush=True)

    res = pd.DataFrame(rows)
    res.to_csv(out / "threshold_experiment.csv", index=False)
    json.dump({"model": args.model, "tracker": Path(args.tracker).name, "min_height": args.min_height,
               "gt_boxes": len(gt)}, open(out / "settings.json", "w"), indent=2)
    print(res.to_string(index=False))


if __name__ == "__main__":
    main()
