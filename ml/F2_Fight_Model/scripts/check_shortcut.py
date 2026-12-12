"""Resolution / quality shortcut check (Task F2.2).

For each clip, computes quality features at three points and reports how well each
feature alone separates fight from non-fight (ROC-AUC; 0.5 = no information):
  source       the frame as stored in the file, at its own resolution
  model_eval   what the model sees at evaluation (after the F2.2 pipeline, before normalize)
  model_train  what the model sees in training, with the quality degradation applied
The goal of F2.2: features that are strong at `source` must be close to 0.5 at
`model_eval` / `model_train`.

Example:
  python scripts/check_shortcut.py --csv data/clips_rwf_split_val.csv --per-class 200 \
      --out results/f2_2_shortcut
Output: features.csv (one row per clip and stage), shortcut_auc.csv, shortcut_auc.md
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fight_model.config import get_config  # noqa: E402
from fight_model.data import load_clips  # noqa: E402
from fight_model.shortcut import frame_features, roc_auc, separability  # noqa: E402
from fight_model.transforms import spatial_pipeline  # noqa: E402
from fight_model.borders import detect_black_borders  # noqa: E402
from fight_model.video import crop_box, decode_clip, resize_short_side, to_rgb  # noqa: E402

FEATURES = ["height", "width", "black_border", "sharpness", "brightness", "contrast"]


def source_middle_frame(path: str) -> np.ndarray:
    cap = cv2.VideoCapture(path)
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    if n > 1:
        cap.set(cv2.CAP_PROP_POS_FRAMES, n // 2)
    ok, f = cap.read()
    if not ok:  # seeking failed: rewind and take the first frame
        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        ok, f = cap.read()
    cap.release()
    if not ok:
        raise RuntimeError(f"cannot read {path}")
    return to_rgb(f)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv", required=True)
    ap.add_argument("--splits", nargs="*", default=None)
    ap.add_argument("--old-prefix", default="/content/RWF-2000")
    ap.add_argument("--new-prefix", default=None)
    ap.add_argument("--preset", default="default")
    ap.add_argument("--keep-black-borders", action="store_true",
                    help="do not cut black bars (to see what the bars alone do)")
    ap.add_argument("--quality-short-side", type=int, default=None,
                    help="quality bottleneck to check (default: the preset's, 240)")
    ap.add_argument("--per-class", type=int, default=200, help="clips per class (0 = all)")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", default="results/f2_2_shortcut")
    ap.add_argument("--quality-sides", type=int, nargs="*", default=None,
                    help="also compare these quality bottlenecks (e.g. 240 200 180 160): which one "
                         "leaves the least sharpness / brightness / border information")
    a = ap.parse_args()

    over = {"eval_crops": 1}  # one image per stage is enough here
    if a.keep_black_borders:
        over["crop_black_borders"] = False
    if a.quality_short_side:
        over.update(quality_short_side=a.quality_short_side,
                    degrade_min_short_side=min(112, a.quality_short_side))
    cfg = get_config(a.preset, **over)
    recs = load_clips(a.csv, a.splits, a.old_prefix, a.new_prefix)
    rng = np.random.default_rng(a.seed)
    chosen = []
    for lab in (0, 1):
        group = [r for r in recs if r.label == lab]
        if a.per_class and len(group) > a.per_class:
            group = [group[i] for i in sorted(rng.choice(len(group), a.per_class, replace=False))]
        chosen += group

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rows, labels, feats = [], [], {s: {f: [] for f in FEATURES}
                                   for s in ("source", "model_eval", "model_train")}
    # training stage with every augmentation that targets a shortcut switched on
    train_cfg = cfg.with_overrides(degrade_prob=1.0, color_jitter_prob=1.0, hflip_prob=0.0)
    for i, r in enumerate(chosen, 1):
        try:
            src = source_middle_frame(r.path)
            frames, _ = decode_clip(r.path, cfg.quality_short_side, cfg.max_clip_seconds,
                                    crop_borders=cfg.crop_black_borders)
            mid = frames[len(frames) // 2: len(frames) // 2 + 1]
            stages = {
                "source": src,
                "model_eval": spatial_pipeline(mid, cfg, train=False)[0],
                "model_train": spatial_pipeline(mid, train_cfg, train=True,
                                                rng=np.random.default_rng([a.seed, i]))[0],
            }
            # black bars are measured before the brightness steps: standardizing turns a
            # remaining black bar grey, and the measure would miss it
            no_photo = cfg.with_overrides(photometric_standardize=False)
            bars = {
                "source": src,
                "model_eval": spatial_pipeline(mid, no_photo, train=False)[0],
                "model_train": spatial_pipeline(mid, no_photo.with_overrides(
                    degrade_prob=1.0, color_jitter_prob=0.0, hflip_prob=0.0), train=True,
                    rng=np.random.default_rng([a.seed, i]))[0],
            }
        except Exception as e:
            print(f"skip {r.clip_id}: {e}")
            continue
        labels.append(r.label)
        for stage, img in stages.items():
            ff = frame_features(img)
            ff["black_border"] = frame_features(bars[stage])["black_border"]
            for f in FEATURES:
                feats[stage][f].append(ff[f])
            rows.append({"clip_id": r.clip_id, "label": r.label, "stage": stage, **ff})
        if i % 50 == 0:
            print(f"{i}/{len(chosen)}", flush=True)

    with open(out / "features.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, ["clip_id", "label", "stage"] + FEATURES)
        w.writeheader()
        w.writerows(rows)

    table = []
    for f in FEATURES:
        row = {"feature": f}
        for stage in feats:
            auc = roc_auc(feats[stage][f], labels)
            row[f"{stage}_auc"] = round(auc, 3)
            row[f"{stage}_gap"] = round(separability(auc), 3)
        table.append(row)

    # ROI cache: how much of the original frame the crop covers (a zoom leak shows here)
    roi_rows = []
    for r in chosen:
        e = r.extra
        if e.get("roi_box") and e.get("orig_width") and e.get("orig_height"):
            x1, y1, x2, y2 = (float(v) for v in e["roi_box"].split())
            frac = (x2 - x1) * (y2 - y1) / (float(e["orig_width"]) * float(e["orig_height"]))
            roi_rows.append((frac, r.label))
    if roi_rows:
        auc = roc_auc([f for f, _ in roi_rows], [l for _, l in roi_rows])
        table.append({"feature": "roi_area_fraction", "source_auc": round(auc, 3),
                      "source_gap": round(separability(auc), 3), "model_eval_auc": "",
                      "model_eval_gap": "", "model_train_auc": "", "model_train_gap": ""})

    with open(out / "shortcut_auc.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, list(table[0]))
        w.writeheader()
        w.writerows(table)

    n_pos, n_neg = int(sum(labels)), len(labels) - int(sum(labels))
    md = [f"Clips: {len(labels)} ({n_pos} fight, {n_neg} non-fight), preset `{a.preset}`.",
          "AUC 0.5 = the feature says nothing about the label; gap = |AUC - 0.5| (0 to 0.5).",
          "roi_area_fraction (ROI cache only): share of the original frame inside the crop.", "",
          "| feature | source AUC | model_eval AUC | model_train AUC |", "|---|---|---|---|"]
    for t in table:
        md.append(f"| {t['feature']} | {t['source_auc']} | {t['model_eval_auc']} | {t['model_train_auc']} |")
    (out / "shortcut_auc.md").write_text("\n".join(md) + "\n")
    (out / "run_info.json").write_text(json.dumps({"csv": a.csv, "preset": a.preset,
                                                   "config": cfg.to_dict(), "clips": len(labels)}, indent=2))
    print("\n".join(md))

    if a.quality_sides:
        sweep_rows = sweep(chosen, cfg, a.quality_sides, a.seed)
        lines = ["", "Quality bottleneck comparison (same clips; AUC of each feature, 0.5 = no information).",
                 "Pick the side with every value closest to 0.5 in BOTH columns; set it as quality_short_side.", "",
                 "| quality side | stage | " + " | ".join(SWEEP_FEATURES) + " | worst gap |",
                 "|---|---|" + "---|" * (len(SWEEP_FEATURES) + 1)]
        for r in sweep_rows:
            lines.append(f"| {r['side']} | {r['stage']} | " + " | ".join(str(r[f]) for f in SWEEP_FEATURES)
                         + f" | {r['worst_gap']} |")
        (out / "quality_sweep.md").write_text("\n".join(lines) + "\n")
        with open(out / "quality_sweep.csv", "w", newline="") as fh:
            w = csv.DictWriter(fh, list(sweep_rows[0]))
            w.writeheader()
            w.writerows(sweep_rows)
        print("\n".join(lines))
    return 0


SWEEP_FEATURES = ["sharpness", "brightness", "contrast", "black_border"]


def sweep(chosen, cfg, sides, seed):
    """Middle frame of each clip, bars cut once, then every bottleneck side."""
    base = []
    for r in chosen:
        try:
            box = detect_black_borders(r.path) if cfg.crop_black_borders else None
            base.append((crop_box(source_middle_frame(r.path), box), r.label))
        except Exception as e:
            print(f"skip {r.clip_id}: {e}")
    y = [lab for _, lab in base]
    rows = []
    for side in sides:
        c = cfg.with_overrides(quality_short_side=side,
                               degrade_min_short_side=min(cfg.degrade_min_short_side, side))
        tc = c.with_overrides(degrade_prob=1.0, color_jitter_prob=1.0, hflip_prob=0.0)
        for stage in ("model_eval", "model_train"):
            vals = {f: [] for f in SWEEP_FEATURES}
            for i, (img, _) in enumerate(base):
                q = resize_short_side(img, side)[None]
                if stage == "model_eval":
                    m = spatial_pipeline(q, c, train=False)[0]
                    mb = spatial_pipeline(q, c.with_overrides(photometric_standardize=False), train=False)[0]
                else:
                    m = spatial_pipeline(q, tc, train=True, rng=np.random.default_rng([seed, i]))[0]
                    mb = spatial_pipeline(q, tc.with_overrides(photometric_standardize=False,
                                                               color_jitter_prob=0.0), train=True,
                                          rng=np.random.default_rng([seed, i]))[0]
                ff = frame_features(m)
                ff["black_border"] = frame_features(mb)["black_border"]
                for f in SWEEP_FEATURES:
                    vals[f].append(ff[f])
            row = {"side": side, "stage": stage}
            for f in SWEEP_FEATURES:
                row[f] = round(roc_auc(vals[f], y), 3)
            row["worst_gap"] = round(max(separability(row[f]) for f in SWEEP_FEATURES), 3)
            rows.append(row)
    return rows


if __name__ == "__main__":
    sys.exit(main())
