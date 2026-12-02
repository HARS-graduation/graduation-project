"""Task 2.5 - Final detection + tracking pipeline, one command.

    video / RTSP / webcam
      -> VideoSource            (2.2, Rahaf)
      -> PersonDetector         (2.1 / 2.3, Rahaf)      configs/detector.yaml
      -> IntegratedTracker      (2.4 Rahaf + 3.2 / 3.4 Rana)   BoT-SORT, Task 1.3 YAML
      -> TrackingJSONFormatter  (3.3, Rana)             validated against the backend schema (4.1)
      -> files and / or backend (4.2, Mohamed Gehad)

Outputs (in --out):
  tracking.jsonl          one validated TrackingFrameIngest per line (what the backend receives)
  tracks_mot.txt          frame,id,x,y,w,h,conf,-1,-1,-1  (for evaluation, Tasks 1.4 / 1.5 / 6.2)
  lifecycle_events.csv    NEW / ACTIVE / LOST / RECOVERED / REMOVED events (Rana's lifecycle manager)
  summary.json            configuration actually used, counts, speed, backend result
  pipeline_demo.mp4       optional (--video), boxes + IDs + trails

Any video, stream or camera works as --source, with no settings to change. Two settings
adapt to each video automatically (person_detection/adaptive.py):
  detector input size     follows the video size (640 for palace, 960 for 1920-wide video)
  lost-track buffer       3 seconds, converted with the video FPS (90 frames for palace)
For palace both give the original values, so the published results are unchanged.
To experiment: --imgsz 1280, --track-buffer-sec 5, --conf 0.25, --model yolo11s.pt

Usage:
  python scripts/run_pipeline.py --source palace.mp4 --out results/final_pipeline
  python scripts/run_pipeline.py --source any_video.mp4 --out results/any
  python scripts/run_pipeline.py --source palace.mp4 --out results/run --post http://127.0.0.1:8000 --ensure-camera
  python scripts/run_pipeline.py --source rtsp://localhost:8554/cam1 --camera-id CAM-001 --out results/live --post http://127.0.0.1:8000
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))  # run_tracking_demo.draw_frame
REPO = ROOT.parents[1]
DEFAULT_TRACKER = ROOT.parent / "Task_1.3" / "botsort_noreid_90.yaml"
# Single source of truth is the backend contract (api/tracking.schema.json, Task 4.1).
# Until the backend branch is merged into main, a copy is kept in configs/.
SCHEMA_CANDIDATES = [REPO / "api" / "tracking.schema.json", ROOT / "configs" / "tracking.schema.json"]

from person_detection.adaptive import DEFAULT_TRACK_BUFFER_SEC, auto_imgsz, probe_video, tracker_yaml_for  # noqa: E402
from person_detection.backend_client import BackendClient, BackendError  # noqa: E402
from person_detection.detector import DetectorConfig  # noqa: E402
from person_detection.tracking_pipeline import TrackingPipeline  # noqa: E402


def find_schema(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit)
    for p in SCHEMA_CANDIDATES:
        if p.exists():
            return p
    raise FileNotFoundError("tracking.schema.json not found; pass --schema")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


def parse_time(s: str | None):
    if not s:
        return None
    t = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if t.utcoffset() is None:
        raise SystemExit("--recording-start needs a timezone, e.g. 2026-12-02T10:00:00Z")
    return t


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", required=True, help="video file, RTSP URL or webcam index")
    ap.add_argument("--out", required=True)
    ap.add_argument("--camera-id", default="CAM-001")
    ap.add_argument("--config", default=str(ROOT / "configs" / "detector.yaml"))
    ap.add_argument("--tracker", default=str(DEFAULT_TRACKER))
    ap.add_argument("--schema", default=None, help="default: api/tracking.schema.json, else configs/ copy")
    ap.add_argument("--max-frames", type=int, default=None)
    ap.add_argument("--recording-start", default=None,
                    help="ISO time of the first frame for recorded videos (default: now, UTC)")
    ap.add_argument("--post", default=None, metavar="BASE_URL", help="send every frame to the backend, e.g. http://127.0.0.1:8000")
    ap.add_argument("--api-key", default=None)
    ap.add_argument("--ensure-camera", action="store_true", help="register --camera-id in the backend if missing")
    ap.add_argument("--video", action="store_true", help="also write pipeline_demo.mp4 (boxes, IDs, trails)")
    tune = ap.add_argument_group("settings (adapt to each video by default; override to experiment)")
    tune.add_argument("--model", help="detector weights, e.g. yolo11s.pt (faster) or yolo11m.pt (default)")
    tune.add_argument("--conf", type=float, help="detector output threshold (default 0.20 from configs/detector.yaml)")
    tune.add_argument("--imgsz", default="auto",
                      help="detector input size: 'auto' (default, follows the video size) or a number (640, 960, 1280)")
    tune.add_argument("--track-buffer-sec", default=str(DEFAULT_TRACK_BUFFER_SEC),
                      help="keep a lost track this many seconds, converted with the video FPS (default 3); "
                           "'yaml' = use the frame count in the tracker YAML as it is")
    args = ap.parse_args(argv)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    schema = find_schema(args.schema)
    det_cfg = DetectorConfig.from_yaml(args.config)
    src_w, src_h, src_fps = probe_video(args.source)
    if args.model:
        det_cfg.model = args.model
    if args.conf is not None:
        det_cfg.conf = args.conf
    det_cfg.imgsz = auto_imgsz(src_w, src_h) if str(args.imgsz) == "auto" else int(args.imgsz)
    tracker_yaml = Path(args.tracker)
    if str(args.track_buffer_sec).lower() != "yaml":
        tracker_yaml = tracker_yaml_for(tracker_yaml, float(args.track_buffer_sec), src_fps, out)
    pipeline = TrackingPipeline(str(tracker_yaml), str(schema), det_cfg)

    client = None
    if args.post:
        client = BackendClient(args.post, api_key=args.api_key)
        client.health()
        if args.ensure_camera:
            print(f"camera {args.camera_id}: {client.ensure_camera(args.camera_id)}")

    writer = None
    trails, seen = {}, set()
    if args.video:
        if not Path(str(args.source)).is_file():
            raise SystemExit("--video works with video files only (it re-reads the file to draw on it)")
        from run_tracking_demo import draw_frame  # same drawing as the demo script
        cap = cv2.VideoCapture(int(args.source) if str(args.source).isdigit() else args.source)
        fps = cap.get(cv2.CAP_PROP_FPS) or 25.0

    n_frames = n_tracks = 0
    backend_errors = []
    t0 = time.perf_counter()
    with open(out / "tracking.jsonl", "w", encoding="utf-8") as fj, open(out / "tracks_mot.txt", "w") as fm:
        for payload in pipeline.run(args.source, camera_id=args.camera_id, max_frames=args.max_frames,
                                    recording_start=parse_time(args.recording_start)):
            n_frames += 1
            n_tracks += len(payload["tracks"])
            fj.write(json.dumps(payload, ensure_ascii=False) + "\n")
            for t in payload["tracks"]:
                x1, y1, x2, y2 = t["bbox"]
                fm.write(f"{payload['frame_id']},{t['track_id']},{x1:.2f},{y1:.2f},{x2 - x1:.2f},{y2 - y1:.2f},"
                         f"{t['confidence']:.3f},-1,-1,-1\n")
            if client is not None:
                try:
                    client.send_frame(payload)
                except BackendError as e:
                    backend_errors.append(str(e))
                    if len(backend_errors) >= 10:
                        raise SystemExit("10 frames rejected by the backend, stopping: " + backend_errors[-1])
            if args.video:
                ok, img = cap.read()
                if ok:
                    from types import SimpleNamespace
                    tracks = [SimpleNamespace(track_id=t["track_id"], x=t["bbox"][0], y=t["bbox"][1],
                                              width=t["bbox"][2] - t["bbox"][0], height=t["bbox"][3] - t["bbox"][1])
                              for t in payload["tracks"]]
                    img = draw_frame(img, tracks, trails, seen, payload["frame_id"],
                                     f"HARS | Final pipeline | {args.camera_id}")
                    if writer is None:
                        writer = cv2.VideoWriter(str(out / "pipeline_demo_raw.mp4"), cv2.VideoWriter_fourcc(*"mp4v"),
                                                 fps, (img.shape[1], img.shape[0]))
                    writer.write(img)
    wall = time.perf_counter() - t0

    lc = pipeline.tracker.lifecycle
    with open(out / "lifecycle_events.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["frame", "track_id", "state"])
        w.writeheader()
        w.writerows(lc.events)
    counts = {}
    for e in lc.events:
        counts[e["state"]] = counts.get(e["state"], 0) + 1

    import torch
    import ultralytics

    summary = {
        "source": str(args.source),
        "camera_id": args.camera_id,
        "frames": n_frames,
        "track_records": n_tracks,
        "unique_track_ids": len(lc.tracks),
        "lifecycle_event_counts": counts,
        "detector": det_cfg.to_dict(),
        "tracker_yaml": tracker_yaml.name,
        "tracker_yaml_sha256": sha256(tracker_yaml),
        "track_buffer_frames": int(pipeline.tracker.tracker.cfg.track_buffer),
        "source_size": [src_w, src_h],
        "source_fps": src_fps,
        "schema": str(schema.relative_to(REPO)) if schema.is_relative_to(REPO) else str(schema),
        "schema_sha256": sha256(schema),
        "ultralytics": ultralytics.__version__,
        "device": pipeline.detector.device,
        "gpu": torch.cuda.get_device_name(0) if torch.cuda.is_available() else None,
        "seconds": round(wall, 2),
        "fps_end_to_end": round(n_frames / wall, 2) if wall else None,
        "backend": None if client is None else {
            "url": args.post, "frames_accepted": client.sent, "frames_rejected": client.failed,
            "first_errors": backend_errors[:3],
        },
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    json.dump(summary, open(out / "summary.json", "w"), indent=2)

    if writer is not None:
        writer.release()
        cap.release()
        raw = out / "pipeline_demo_raw.mp4"
        if shutil.which("ffmpeg"):
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw), "-c:v", "libx264", "-preset",
                            "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", str(out / "pipeline_demo.mp4")], check=False)
            raw.unlink(missing_ok=True)
        else:
            raw.rename(out / "pipeline_demo.mp4")

    print(json.dumps({k: v for k, v in summary.items() if k not in ("detector",)}, indent=2))


if __name__ == "__main__":
    main()
