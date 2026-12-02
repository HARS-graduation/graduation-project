"""Detection + tracking demo video (Tasks 2.3 + 2.4).

Runs the full pipeline on a video and draws the result:

    VideoSource -> PersonDetector (configs/detector.yaml) -> PersonTracker (Task 1.3 BoT-SORT YAML)

Every person gets a box, a stable ID label (same colour for the same ID) and a
short trail of where they walked in the last second.

Outputs (in --out):
  tracking_demo.mp4   the demo video
  tracks.csv          frame, id, x, y, w, h, conf (same format as Rana's tracking_association.csv)
  summary.json        frames, unique IDs, speed

Usage:
  python scripts/run_tracking_demo.py --source palace.mp4 --out results/demo
"""
from __future__ import annotations

import argparse
import colorsys
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import cv2
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DEFAULT_TRACKER = ROOT.parent / "Task_1.3" / "botsort_noreid_90.yaml"

from person_detection import VideoSource  # noqa: E402
from person_detection.detector import DetectorConfig, PersonDetector  # noqa: E402
from person_detection.adaptive import DEFAULT_TRACK_BUFFER_SEC, auto_imgsz, probe_video, tracker_yaml_for  # noqa: E402
from person_detection.tracker_adapter import PersonTracker  # noqa: E402

FONT = cv2.FONT_HERSHEY_SIMPLEX


def id_color(track_id: int):
    """Stable, well-separated BGR colour per ID (golden-ratio hue steps)."""
    r, g, b = colorsys.hsv_to_rgb((track_id * 0.618033988749895) % 1.0, 0.75, 1.0)
    return int(b * 255), int(g * 255), int(r * 255)


def draw_frame(img, tracks, trails, seen, frame_id, title):
    for t in tracks:
        c = id_color(t.track_id)
        x, y, w, h = int(t.x), int(t.y), int(t.width), int(t.height)
        cv2.rectangle(img, (x, y), (x + w, y + h), c, 2)
        label = f"ID {t.track_id}"
        (tw, th), _ = cv2.getTextSize(label, FONT, 0.6, 2)
        cv2.rectangle(img, (x, max(0, y - th - 8)), (x + tw + 8, y), c, -1)
        cv2.putText(img, label, (x + 4, max(th + 2, y - 5)), FONT, 0.6, (0, 0, 0), 2)
        pts = trails.setdefault(t.track_id, [])
        pts.append((x + w // 2, y + h))  # feet position
        for a, b in zip(pts[-30:], pts[-29:]):
            cv2.line(img, a, b, c, 2)
        seen.add(t.track_id)
    W = img.shape[1]
    band = img.copy()
    cv2.rectangle(band, (0, 0), (W, 44), (0, 0, 0), -1)
    img = cv2.addWeighted(band, 0.6, img, 0.4, 0)
    cv2.putText(img, title, (12, 30), FONT, 0.75, (255, 255, 255), 2)
    info = f"frame {frame_id}   people now: {len(tracks)}   IDs so far: {len(seen)}"
    (tw, _), _ = cv2.getTextSize(info, FONT, 0.65, 2)
    cv2.putText(img, info, (W - tw - 12, 30), FONT, 0.65, (0, 255, 255), 2)
    return img


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", required=True, help="video file, RTSP URL or webcam index")
    ap.add_argument("--out", required=True)
    ap.add_argument("--config", default=str(ROOT / "configs" / "detector.yaml"))
    ap.add_argument("--tracker", default=str(DEFAULT_TRACKER))
    ap.add_argument("--max-frames", type=int, default=None)
    ap.add_argument("--imgsz", default="auto", help="'auto' (default, follows the video size) or a number")
    ap.add_argument("--track-buffer-sec", default=str(DEFAULT_TRACK_BUFFER_SEC),
                    help="seconds to keep lost tracks (default 3), or 'yaml' to use the YAML frame count")
    args = ap.parse_args(argv)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    cfg = DetectorConfig.from_yaml(args.config)
    src_w, src_h, src_fps = probe_video(args.source)
    cfg.imgsz = auto_imgsz(src_w, src_h) if str(args.imgsz) == "auto" else int(args.imgsz)
    tracker_yaml = Path(args.tracker)
    if str(args.track_buffer_sec).lower() != "yaml":
        tracker_yaml = tracker_yaml_for(tracker_yaml, float(args.track_buffer_sec), src_fps, out)
    detector = PersonDetector(cfg)
    tracker = PersonTracker(tracker_yaml)
    title = f"HARS | Person Detection ({Path(cfg.model).stem.upper()}) + Tracking (BoT-SORT)"

    rows, trails, seen = [], {}, set()
    writer = None
    raw = out / "tracking_demo_raw.mp4"
    t0 = time.perf_counter()
    with VideoSource(args.source, max_frames=args.max_frames) as src:
        detector.warmup((src.height, src.width, 3))
        for frame in src:
            fd = detector.detect(frame)
            tracks = tracker.update(fd, frame.image)
            rows += [t.to_row() for t in tracks]
            img = draw_frame(frame.image.copy(), tracks, trails, seen, frame.frame_id, title)
            if writer is None:
                writer = cv2.VideoWriter(str(raw), cv2.VideoWriter_fourcc(*"mp4v"),
                                         src.fps / src.frame_stride, (img.shape[1], img.shape[0]))
            writer.write(img)
            n_frames = frame.frame_id
    wall = time.perf_counter() - t0
    if writer is not None:
        writer.release()

    pd.DataFrame(rows, columns=["frame", "id", "x", "y", "w", "h", "conf"]).to_csv(out / "tracks.csv", index=False)
    summary = {"source": str(args.source), "frames": n_frames, "unique_ids": len(seen),
               "track_rows": len(rows), "detector": cfg.to_dict(), "tracker": tracker_yaml.name,
               "track_buffer_frames": int(tracker.cfg.track_buffer), "source_size": [src_w, src_h], "source_fps": src_fps,
               "device": detector.device, "fps_end_to_end": round(n_frames / wall, 2)}
    json.dump(summary, open(out / "summary.json", "w"), indent=2)

    final = out / "tracking_demo.mp4"
    if shutil.which("ffmpeg"):  # H.264 so it plays in browsers, Colab and GitHub
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw), "-c:v", "libx264",
                        "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", str(final)], check=False)
        raw.unlink(missing_ok=True)
    else:
        raw.rename(final)
    print(json.dumps({k: v for k, v in summary.items() if k != "detector"}, indent=2))
    print("video:", final)


if __name__ == "__main__":
    main()
