"""Fight scores from a trained model (Task F2.3 output).

Two modes, both in the formats of F1.4 (evaluate_fight.py):

  clips: one score per clip of a split CSV  ->  clip_id,score
    python scripts/predict.py --checkpoint best.pt --csv clips_cached.csv --split val --out val_preds.csv

  video: sliding 5 s windows every 1 s over a long video  ->  video,start_sec,end_sec,score
    python scripts/predict.py --checkpoint best.pt --video camera.mp4 --out events.csv
    (add --tracks tracking.jsonl to score each group of close people instead of the whole
    frame; the row then also lists the track ids, and windows with nobody close are skipped)

The checkpoint carries the input settings and the threshold chosen in F2.4; rows with
score >= threshold are what F3.2 turns into alerts.
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import torch  # noqa: E402

from fight_model.borders import detect_black_borders  # noqa: E402
from fight_model.config import ClipInputConfig  # noqa: E402
from fight_model.data import ClipLoader, FightClipDataset, load_clips  # noqa: E402
from fight_model.model import load_checkpoint  # noqa: E402
from fight_model.transforms import resize_clip_short_side  # noqa: E402
from fight_model.video import iter_windows, probe  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--checkpoint", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--csv")
    ap.add_argument("--split", default=None)
    ap.add_argument("--video")
    ap.add_argument("--tracks", default=None, help="tracking.jsonl of --video (person-ROI scoring)")
    ap.add_argument("--window", type=float, default=5.0)
    ap.add_argument("--stride", type=float, default=1.0)
    ap.add_argument("--eval-crops", type=int, choices=[1, 3], default=None,
                    help="default: what the checkpoint was evaluated with")
    ap.add_argument("--batch-size", type=int, default=8)
    ap.add_argument("--device", default="auto")
    a = ap.parse_args()
    if bool(a.csv) == bool(a.video):
        sys.exit("give exactly one of --csv or --video")

    device = torch.device("cuda" if (a.device == "auto" and torch.cuda.is_available())
                          else ("cpu" if a.device == "auto" else a.device))
    model, ck = load_checkpoint(a.checkpoint, map_location=device)
    model.to(device)
    cfg_d = dict(ck["config"])
    for k in ("mean", "std", "jpeg_quality", "contrast_range", "gamma_range", "standardize_gain"):
        if k in cfg_d:
            cfg_d[k] = tuple(cfg_d[k])
    crops = a.eval_crops or ck.get("final_eval_crops", 1)
    cfg = ClipInputConfig(**cfg_d).with_overrides(eval_crops=crops)
    thr = ck.get("threshold", 0.5)
    print(f"model {ck['backbone']} (epoch {ck.get('epoch')}), threshold {thr:.2f}, {crops} crop(s)")

    if a.csv:
        recs = load_clips(a.csv, [a.split] if a.split else None)
        ds = FightClipDataset(recs, cfg, train=False)
        dl = torch.utils.data.DataLoader(ds, batch_size=max(1, a.batch_size // crops), num_workers=2)
        scores = []
        with torch.no_grad():
            for b in dl:
                scores.append(model.fight_score(b["video"].to(device)).cpu())
        scores = torch.cat(scores).numpy()
        with open(a.out, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["clip_id", "score"])
            for r, s in zip(recs, scores):
                w.writerow([r.clip_id, f"{float(s):.6f}"])
        print(f"{len(recs)} clips -> {a.out}; {int((scores >= thr).sum())} at or above the threshold")
        return 0

    # ---------------------------------------------------------------- video mode
    loader = ClipLoader(cfg)
    info = probe(a.video)
    name = Path(a.video).name
    rows = []
    if a.tracks:
        from fight_model.roi import load_tracking_jsonl, window_inputs
        tracks = load_tracking_jsonl(a.tracks)
        for wdw in iter_windows(a.video, cfg.quality_short_side, a.window, a.stride, keep_full=True):
            best, ids = 0.0, ""
            for g, x in window_inputs(wdw, tracks, info.fps, loader, fallback="skip"):
                s = float(model.fight_score(torch.from_numpy(x)[None].to(device))[0])
                if s > best:
                    best, ids = s, " ".join(map(str, g.track_ids)) if g else ""
            rows.append([name, f"{wdw.start_s:.2f}", f"{wdw.end_s:.2f}", f"{best:.6f}", ids])
        header = ["video", "start_sec", "end_sec", "score", "track_ids"]
    else:
        box = detect_black_borders(a.video) if cfg.crop_black_borders else None
        for wdw in iter_windows(a.video, cfg.quality_short_side, a.window, a.stride):
            frames = wdw.frames
            if box is not None:  # bars found once per video, cut in quality-resolution pixels
                sx, sy = frames.shape[2] / info.width, frames.shape[1] / info.height
                x1, y1, x2, y2 = (int(round(box[0] * sx)), int(round(box[1] * sy)),
                                  int(round(box[2] * sx)), int(round(box[3] * sy)))
                frames = resize_clip_short_side(np.ascontiguousarray(frames[:, y1:y2, x1:x2]),
                                                cfg.quality_short_side)
            x = torch.from_numpy(loader.frames_to_input(frames, train=False))[None].to(device)
            rows.append([name, f"{wdw.start_s:.2f}", f"{wdw.end_s:.2f}",
                         f"{float(model.fight_score(x)[0]):.6f}"])
        header = ["video", "start_sec", "end_sec", "score"]
    with open(a.out, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(rows)
    n_hi = sum(float(r[3]) >= thr for r in rows)
    print(f"{len(rows)} windows -> {a.out}; {n_hi} at or above the threshold {thr:.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
