"""Build the 240p clip cache and a matching split CSV (Task F2.2). Run once per dataset.

Example (Colab, data from Ahmed's notebook in /content/RWF-2000, cache on Drive):
  python scripts/build_cache.py --csv data/clips_rwf_split.csv \
      --out-dir /content/drive/MyDrive/HARS/fight_cache --workers 2

Output in --out-dir:
  <split>/<label>/<clip>.mp4   cached clips
  clips_cached.csv             same rows and columns as the input, clip_path -> cached file,
                               plus orig_width, orig_height, orig_fps, orig_frames, cache_codec
  cache_report.json            counts, failures, time
Re-running skips clips already in the cache (safe to resume after a Colab disconnect).

Person-centred cache (ROI, see fight_model/roi.py): first run scripts/track_clips.py, then
  python scripts/build_cache.py --csv data/clips_rwf_split.csv --tracks-dir <tracks> \
      --out-dir /content/drive/MyDrive/HARS/fight_cache_roi
Each clip is cut around the group of close people with the most "close" frames (from the
full-resolution frames), then resized to 240 px. Clips with no close pair are cut around
everybody detected (--roi-fallback people, default; whole frame if nobody), use the whole
frame (full), or are left out (skip). "full" is NOT recommended for training: fight clips
would be zoomed and non-fight clips not, and the model could learn that difference.
Extra columns: roi_mode (group / people / full), roi_box, roi_track_ids, roi_groups.
Check cache_report.json -> roi.mode_by_label: the modes should not split by label.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fight_model.cache import cache_clip  # noqa: E402
from fight_model.data import rebase_path  # noqa: E402
from fight_model.roi import (RoiConfig, find_groups, full_frame_box, load_tracking_jsonl,  # noqa: E402
                             people_box, scale_box)
from fight_model.video import probe  # noqa: E402

EXTRA = ["orig_width", "orig_height", "orig_fps", "orig_frames", "cache_codec", "border_box"]
ROI_EXTRA = ["roi_mode", "roi_box", "roi_track_ids", "roi_groups"]


def safe_name(clip_id: str, ext: str = ".mp4") -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "__", clip_id).strip("_") + ext


class Skipped(Exception):
    """Clip left out on purpose (ROI mode, no group, --roi-fallback skip)."""


def choose_roi(tracks_path, roi_cfg, fallback, video_size):
    """ROI in the pixels of the video file (tracking may have run on a resized copy)."""
    frames = load_tracking_jsonl(tracks_path)
    if not frames:
        raise ValueError(f"empty tracking file {tracks_path}")
    track_size = (frames[0].width, frames[0].height)
    groups = find_groups(frames, roi_cfg)
    if groups:
        g = groups[0]
        box = scale_box(g.box, track_size, video_size)
        return box, {"roi_mode": "group", "roi_box": " ".join(map(str, box)),
                       "roi_track_ids": " ".join(map(str, g.track_ids)), "roi_groups": len(groups)}
    if fallback == "skip":
        raise Skipped("no group of close people")
    if fallback == "people":
        box = people_box(frames, roi_cfg)
        if box is not None:
            box = scale_box(box, track_size, video_size)
            return box, {"roi_mode": "people", "roi_box": " ".join(map(str, box)),
                         "roi_track_ids": "", "roi_groups": 0}
    box = full_frame_box(*video_size)
    return None, {"roi_mode": "full", "roi_box": " ".join(map(str, box)),
                  "roi_track_ids": "", "roi_groups": 0}


def job(args):
    src, dst, short_side, tracks_path, roi_cfg, fallback, crop_borders = args
    t = time.time()
    try:
        roi, roi_meta = None, {}
        if tracks_path is not None:
            if not Path(tracks_path).is_file():
                raise FileNotFoundError(f"no tracking file {tracks_path} (run scripts/track_clips.py)")
            info = probe(src)
            roi, roi_meta = choose_roi(tracks_path, roi_cfg, fallback, (info.width, info.height))
        if Path(dst).is_file() and Path(dst).stat().st_size > 0:
            info = probe(src)
            meta = {"orig_width": info.width, "orig_height": info.height,
                    "orig_fps": round(info.fps, 3), "orig_frames": info.frames_reported,
                    "cache_codec": "existing", "border_box": ""}
        else:
            meta = cache_clip(src, dst + ".part.mp4", short_side, roi=roi,
                              crop_borders=crop_borders and roi is None)
            Path(dst + ".part.mp4").replace(dst)
        meta.update(roi_meta)
        return dst, meta, None, time.time() - t
    except Skipped as e:
        return dst, None, f"SKIPPED: {e}", time.time() - t
    except Exception as e:  # report and continue with the other clips
        return dst, None, f"{type(e).__name__}: {e}", time.time() - t


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv", required=True, help="F1.3 split CSV (clips_rwf_split.csv)")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--old-prefix", default="/content/RWF-2000", help="clip_path prefix in the CSV")
    ap.add_argument("--new-prefix", default=None, help="where that folder is on this machine")
    ap.add_argument("--quality-short-side", type=int, default=240)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--limit", type=int, default=0, help="only the first N rows (quick test)")
    ap.add_argument("--keep-black-borders", action="store_true",
                    help="do not cut black bars (default: cut them, see fight_model/borders.py)")
    roi = ap.add_argument_group("person-centred ROI (optional)")
    roi.add_argument("--tracks-dir", default=None, help="folder of <clip>.jsonl from scripts/track_clips.py")
    roi.add_argument("--roi-fallback", choices=["people", "full", "skip"], default="people")
    roi.add_argument("--near-factor", type=float, default=RoiConfig.near_factor)
    roi.add_argument("--margin", type=float, default=RoiConfig.margin)
    a = ap.parse_args()
    roi_cfg = RoiConfig(near_factor=a.near_factor, margin=a.margin)

    out_dir = Path(a.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(a.csv, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        fields = list(reader.fieldnames)
        rows = list(reader)
    if a.limit:
        rows = rows[: a.limit]

    jobs, keep = [], []
    for r in rows:
        if r.get("label") == "uncertain":
            continue  # never used for training or metrics (F1.1)
        src = rebase_path(r["clip_path"], a.old_prefix, a.new_prefix)
        dst = out_dir / (r.get("split") or "nosplit") / r["label"] / safe_name(r["clip_id"])
        tracks = (str(Path(a.tracks_dir) / safe_name(r["clip_id"], ".jsonl"))
                  if a.tracks_dir else None)
        jobs.append((src, str(dst), a.quality_short_side, tracks, roi_cfg, a.roi_fallback,
                     not a.keep_black_borders))
        keep.append(r)

    t0 = time.time()
    results = []
    with ProcessPoolExecutor(max_workers=max(1, a.workers)) as pool:
        for i, res in enumerate(pool.map(job, jobs, chunksize=4), 1):
            results.append(res)
            if i % 50 == 0 or i == len(jobs):
                print(f"{i}/{len(jobs)} clips, {time.time() - t0:.0f} s", flush=True)

    failures, skipped, out_rows = [], [], []
    for r, (dst, meta, err, _) in zip(keep, results):
        if err and err.startswith("SKIPPED"):
            skipped.append({"clip_id": r["clip_id"], "label": r["label"], "reason": err})
            continue
        if err:
            failures.append({"clip_id": r["clip_id"], "source": r["clip_path"], "error": err})
            continue
        row = dict(r, clip_path=dst)
        row.update({k: meta[k] for k in EXTRA + ROI_EXTRA if k in meta})
        out_rows.append(row)

    with open(out_dir / "clips_cached.csv", "w", newline="", encoding="utf-8") as fh:
        extra = EXTRA + (ROI_EXTRA if a.tracks_dir else [])
        w = csv.DictWriter(fh, fields + [c for c in extra if c not in fields])
        w.writeheader()
        w.writerows(out_rows)
    report = {
        "input_csv": a.csv, "rows_in": len(rows), "cached": len(out_rows),
        "failed": len(failures), "failures": failures[:50],
        "skipped": len(skipped), "skipped_by_label": {lab: sum(s["label"] == lab for s in skipped)
                                                      for lab in ("fight", "non_fight")},
        "quality_short_side": a.quality_short_side,
        "black_borders_cut": sum(1 for r in out_rows if r.get("border_box")),
        "black_borders_cut_by_label": {lab: sum(1 for r in out_rows if r.get("border_box") and r["label"] == lab)
                                       for lab in ("fight", "non_fight")},
        "seconds": round(time.time() - t0, 1),
        "mean_seconds_per_clip": round(sum(r[3] for r in results) / max(1, len(results)), 3),
    }
    (out_dir / "cache_report.json").write_text(json.dumps(report, indent=2))
    if a.tracks_dir:
        modes = [r.get("roi_mode") for r in out_rows]
        report["roi"] = {"tracks_dir": a.tracks_dir, "fallback": a.roi_fallback,
                         "config": dict(roi_cfg.__dict__),
                         "modes": {m: modes.count(m) for m in ("group", "people", "full")},
                         "mode_by_label": {lab: {m: sum(1 for r in out_rows if r["label"] == lab
                                                        and r.get("roi_mode") == m)
                                                 for m in ("group", "people", "full")}
                                           for lab in ("fight", "non_fight")}}
        (out_dir / "cache_report.json").write_text(json.dumps(report, indent=2))
    print(json.dumps({k: v for k, v in report.items() if k != "failures"}, indent=2))
    if failures:
        print(f"WARNING: {len(failures)} clips failed, see cache_report.json")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
