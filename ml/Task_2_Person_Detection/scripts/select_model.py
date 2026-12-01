"""Task 2.1 - Person detection model selection.

Runs every candidate model on the same video, evaluates it against Ahmed's GT
(Task 1.2) with the same rules as Task 1.3 (IoU 0.5, boxes shorter than 80 px
removed on both sides), and measures speed.

Each model is run once with a very low threshold (0.01) so the whole
precision-recall curve is available; thresholds are applied afterwards.

Usage:
  python scripts/select_model.py --video palace.mp4 --gt palace/gt/gt.txt --out results/model_selection \
      --models yolo11n.pt yolo11s.pt yolo11m.pt rtdetr-l.pt
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from person_detection import VideoSource  # noqa: E402
from person_detection.detector import DetectorConfig, PersonDetector  # noqa: E402
from person_detection.metrics import evaluate_detections, frames_to_mot_df, load_mot, prf_at  # noqa: E402


def run_model(model: str, video: str, imgsz: int, device):
    cfg = DetectorConfig(model=model, conf=0.01, imgsz=imgsz, device=device)
    det = PersonDetector(cfg)
    frames_out = []
    with VideoSource(video) as src:
        det.warmup((src.height, src.width, 3))
        t0 = time.perf_counter()
        for frame in src:
            frames_out.append(det.detect(frame))
        wall = time.perf_counter() - t0
    infer = [f.inference_ms for f in frames_out]
    return frames_out, {
        "device": det.device,
        "mean_inference_ms": sum(infer) / len(infer),
        "fps_inference": 1000.0 / (sum(infer) / len(infer)),
        "fps_end_to_end": len(frames_out) / wall,
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--gt", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--models", nargs="+", default=["yolo11n.pt", "yolo11s.pt", "yolo11m.pt", "rtdetr-l.pt"])
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--min-height", type=float, default=80.0, help="same evaluation filter as Task 1.3")
    ap.add_argument("--device", default=None)
    ap.add_argument("--reuse", action="store_true", help="reuse saved det_<model>.txt, only re-evaluate")
    args = ap.parse_args(argv)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    gt = load_mot(args.gt, min_height=args.min_height)
    gt_all = load_mot(args.gt)

    rows, curves = [], []
    for model in args.models:
        name = Path(model).stem
        det_path = out / f"det_{name}.txt"
        speed_path = out / f"speed_{name}.json"
        if args.reuse and det_path.exists():
            pred = pd.read_csv(det_path)
            speed = json.load(open(speed_path))
        else:
            print(f"[{name}] running ...", flush=True)
            frames, speed = run_model(model, args.video, args.imgsz, args.device)
            pred = frames_to_mot_df(frames)
            pred.to_csv(det_path, index=False)
            json.dump(speed, open(speed_path, "w"), indent=2)
        pred_f = pred[pred.h >= args.min_height]

        rep = evaluate_detections(gt, pred_f)
        m = rep["matched"]
        at10 = prf_at(m, len(gt), 0.10)
        at25 = prf_at(m, len(gt), 0.25)
        best = rep["best_f1"]
        rows.append({
            "model": name,
            "AP50": round(rep["AP50"], 4),
            "best_F1": round(best["f1"], 4),
            "best_F1_thr": best["threshold"],
            "P@0.25": round(at25["precision"], 4), "R@0.25": round(at25["recall"], 4),
            "FP@0.25": at25["FP"], "FN@0.25": at25["FN"],
            "P@0.10": round(at10["precision"], 4), "R@0.10": round(at10["recall"], 4),
            "FP@0.10": at10["FP"], "FN@0.10": at10["FN"],
            "device": speed["device"],
            "ms_per_frame": round(speed["mean_inference_ms"], 1),
            "FPS_infer": round(speed["fps_inference"], 1),
            "FPS_e2e": round(speed["fps_end_to_end"], 1),
        })
        c = rep["curve"].copy()
        c.insert(0, "model", name)
        curves.append(c)
        print(rows[-1], flush=True)

    res = pd.DataFrame(rows)
    res.to_csv(out / "model_selection.csv", index=False)
    pd.concat(curves).to_csv(out / "pr_curves.csv", index=False)
    json.dump({"video": args.video, "gt_boxes_evaluated": len(gt), "gt_boxes_total": len(gt_all),
               "min_height": args.min_height, "imgsz": args.imgsz, "iou_thr": 0.5},
              open(out / "eval_settings.json", "w"), indent=2)
    print(res.to_string(index=False))


if __name__ == "__main__":
    main()
