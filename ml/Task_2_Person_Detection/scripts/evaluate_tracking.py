"""Evaluate any tracking output against a MOT ground truth (Tasks 2.5, 1.4, 1.5, 6.2).

Same rules as Task 1.3: motmetrics, IoU 0.5, boxes shorter than --min-height
removed from both GT and predictions.

Accepts either a MOT file (frame,id,x,y,w,h,...) or the pipeline's
tracking.jsonl (bbox in x1,y1,x2,y2).

Usage:
  python scripts/evaluate_tracking.py --pred results/final_pipeline/tracks_mot.txt --gt palace/gt/gt.txt
  python scripts/evaluate_tracking.py --pred results/final_pipeline/tracking.jsonl --gt palace/gt/gt.txt --out eval.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from person_detection.metrics import load_mot  # noqa: E402
from person_detection.track_metrics import evaluate_tracks  # noqa: E402


def load_pred(path: str) -> pd.DataFrame:
    if path.endswith(".jsonl"):
        rows = []
        for line in open(path, encoding="utf-8"):
            fr = json.loads(line)
            for t in fr["tracks"]:
                x1, y1, x2, y2 = t["bbox"]
                rows.append([fr["frame_id"], t["track_id"], x1, y1, x2 - x1, y2 - y1, t["confidence"]])
        return pd.DataFrame(rows, columns=["frame", "id", "x", "y", "w", "h", "conf"])
    return load_mot(path)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--pred", required=True)
    ap.add_argument("--gt", required=True)
    ap.add_argument("--min-height", type=float, default=80.0)
    ap.add_argument("--iou", type=float, default=0.5)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    gt = load_mot(args.gt, min_height=args.min_height)
    pred = load_pred(args.pred)
    if pred.frame.max() != gt.frame.max() or pred.frame.min() != gt.frame.min():
        print(f"WARNING: frame ranges differ (pred {pred.frame.min()}-{pred.frame.max()}, "
              f"gt {gt.frame.min()}-{gt.frame.max()}). Check that the same video was used.")
    pred = pred[pred.h >= args.min_height]
    res = {
        **evaluate_tracks(gt, pred, iou_thr=args.iou),
        "pred_ids": int(pred.id.nunique()), "gt_people": int(gt.id.nunique()),
        "gt_boxes": int(len(gt)), "pred_boxes": int(len(pred)),
        "min_height": args.min_height, "iou": args.iou,
    }
    print(json.dumps(res, indent=2))
    if args.out:
        json.dump(res, open(args.out, "w"), indent=2)


if __name__ == "__main__":
    main()
