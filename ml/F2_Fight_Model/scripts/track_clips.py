"""Run the team's detection + tracking pipeline on every training clip (Task F2.2, ROI option).

Uses exactly the production code of ml/Task_2_Person_Detection (YOLO11m + BoT-SORT,
TrackingPipeline, configs/detector.yaml, Task 1.3 tracker YAML), so training ROIs come
from the same detector and tracker as the live system. Writes one tracking.jsonl-format
file per clip: <tracks-dir>/<clip>.jsonl (same name rule as build_cache.py).
Needs a GPU runtime: ~296,000 frames for RWF-2000, about 3 h on a T4 at ~30 FPS. Resumes: clips already done are skipped.

Example:
  python scripts/track_clips.py --csv data/clips_rwf_split.csv \
      --tracks-dir /content/drive/MyDrive/HARS/fight_tracks
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
# ml/Task_2_Person_Detection, next to this folder (ml/F2_Fight_Model) or one level up
TASK2 = next((p for p in (ROOT.parent / "Task_2_Person_Detection",
                          ROOT.parents[1] / "Task_2_Person_Detection") if p.is_dir()),
             ROOT.parent / "Task_2_Person_Detection")

from fight_model.data import rebase_path  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_cache import safe_name  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv", required=True)
    ap.add_argument("--tracks-dir", required=True)
    ap.add_argument("--old-prefix", default="/content/RWF-2000")
    ap.add_argument("--new-prefix", default=None)
    ap.add_argument("--task2-dir", default=str(TASK2), help="path to ml/Task_2_Person_Detection")
    ap.add_argument("--model", default=None, help="override detector weights (e.g. yolo11s.pt, faster)")
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()

    task2 = Path(a.task2_dir)
    sys.path.insert(0, str(task2))
    sys.path.insert(0, str(task2 / "scripts"))
    from person_detection.adaptive import auto_imgsz, probe_video, tracker_yaml_for  # noqa: E402
    from person_detection.detector import DetectorConfig  # noqa: E402
    from person_detection.tracking_pipeline import TrackingPipeline  # noqa: E402
    from run_pipeline import DEFAULT_TRACK_BUFFER_SEC, DEFAULT_TRACKER, find_schema  # noqa: E402

    out = Path(a.tracks_dir)
    out.mkdir(parents=True, exist_ok=True)
    with open(a.csv, newline="", encoding="utf-8") as fh:
        rows = [r for r in csv.DictReader(fh) if r.get("label") != "uncertain"]
    if a.limit:
        rows = rows[: a.limit]

    det_cfg = DetectorConfig.from_yaml(task2 / "configs" / "detector.yaml")
    if a.model:
        det_cfg.model = a.model
    pipelines = {}  # one pipeline per FPS (the tracker buffer is set in frames)
    t0, done, failed = time.time(), 0, []
    for i, r in enumerate(rows, 1):
        dst = out / safe_name(r["clip_id"], ".jsonl")
        if dst.is_file() and dst.stat().st_size > 0:
            continue
        src = rebase_path(r["clip_path"], a.old_prefix, a.new_prefix)
        try:
            w, h, fps = probe_video(src)
            key = round(fps, 2)
            if key not in pipelines:
                yaml = tracker_yaml_for(Path(DEFAULT_TRACKER), float(DEFAULT_TRACK_BUFFER_SEC), fps, out)
                pipelines[key] = TrackingPipeline(str(yaml), str(find_schema(None)), det_cfg)
            pipe = pipelines[key]
            pipe.detector.config.imgsz = auto_imgsz(w, h)   # same rule as run_pipeline.py
            tmp = dst.with_suffix(".part")
            with open(tmp, "w", encoding="utf-8") as fj:
                for payload in pipe.run(src, camera_id="RWF"):
                    fj.write(json.dumps(payload, ensure_ascii=False) + "\n")
            tmp.replace(dst)
            done += 1
        except Exception as e:
            failed.append({"clip_id": r["clip_id"], "error": f"{type(e).__name__}: {e}"})
        if i % 25 == 0 or i == len(rows):
            print(f"{i}/{len(rows)} clips, {time.time() - t0:.0f} s, failed {len(failed)}", flush=True)

    report = {"csv": a.csv, "clips": len(rows), "tracked_now": done, "failed": failed,
              "detector": det_cfg.to_dict(), "seconds": round(time.time() - t0, 1)}
    (out / "track_report.json").write_text(json.dumps(report, indent=2))
    print(json.dumps({k: v for k, v in report.items() if k != "failed"}, indent=2),
          f"\nfailed: {len(failed)}")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
