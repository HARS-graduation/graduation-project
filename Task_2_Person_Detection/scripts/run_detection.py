"""Run person detection on a video file or stream (Task 2.3).

Outputs (in --out):
  detections.jsonl   one JSON object per frame (schema.FrameDetections.to_dict)
  det.txt            MOT detection format: frame,-1,x,y,w,h,conf,-1,-1,-1
  run_info.json      config, video info, speed
  preview.mp4        optional (--preview): boxes drawn on the video

Usage:
  python scripts/run_detection.py --source palace.mp4 --out results/run_palace --preview
  python scripts/run_detection.py --source rtsp://localhost:8554/cam1 --out results/live --max-frames 300
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from person_detection import VideoSource  # noqa: E402
from person_detection.adaptive import auto_imgsz, probe_video  # noqa: E402
from person_detection.detector import DetectorConfig, PersonDetector  # noqa: E402


def draw(image, fd, display_conf: float, scale: float = 1.0):
    """Boxes are in original pixels; ``scale`` maps them onto a downscaled image."""
    for d in fd.detections:
        if d.confidence < display_conf:
            continue
        p1 = (int(d.x1 * scale), int(d.y1 * scale))
        p2 = (int(d.x2 * scale), int(d.y2 * scale))
        cv2.rectangle(image, p1, p2, (0, 200, 255), 2)
        cv2.putText(image, f"{d.confidence:.2f}", (p1[0], max(15, p1[1] - 5)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 200, 255), 1)
    cv2.putText(image, f"frame {fd.frame_id}  people(conf>={display_conf}): "
                f"{sum(d.confidence >= display_conf for d in fd.detections)}",
                (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
    return image


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", required=True, help="video file, RTSP URL, or webcam index")
    ap.add_argument("--config", default=str(ROOT / "configs" / "detector.yaml"))
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", help="override model in config")
    ap.add_argument("--conf", type=float, help="override output confidence threshold")
    ap.add_argument("--camera-id", default=None)
    ap.add_argument("--max-frames", type=int, default=None)
    ap.add_argument("--preview", action="store_true", help="write preview.mp4")
    ap.add_argument("--display-conf", type=float, default=0.25, help="only for drawing the preview")
    ap.add_argument("--imgsz", default="auto", help="'auto' (default, follows the video size) or a number")
    args = ap.parse_args(argv)

    import yaml

    cfg_all = yaml.safe_load(open(args.config, encoding="utf-8"))
    cfg = DetectorConfig.from_yaml(args.config)
    if args.model:
        cfg.model = args.model
    if args.conf is not None:
        cfg.conf = args.conf
    vcfg = cfg_all.get("video", {})
    if str(args.imgsz) == "auto":
        w, h, _ = probe_video(args.source)
        cfg.imgsz = auto_imgsz(w, h)
    else:
        cfg.imgsz = int(args.imgsz)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    src = VideoSource(
        args.source, camera_id=args.camera_id or vcfg.get("camera_id", "cam-01"),
        frame_stride=vcfg.get("frame_stride", 1), max_width=vcfg.get("max_width"),
        max_frames=args.max_frames,
    )
    det = PersonDetector(cfg)
    det.warmup((src.height, src.width, 3))

    writer = None
    n_frames = n_boxes = 0
    infer_ms = []
    t0 = time.perf_counter()
    with src, open(out / "detections.jsonl", "w", encoding="utf-8") as fj, open(out / "det.txt", "w") as fm:
        for frame in src:
            fd = det.detect(frame)
            fj.write(json.dumps(fd.to_dict(), ensure_ascii=False) + "\n")
            for row in fd.to_mot_rows():
                fm.write(row + "\n")
            n_frames += 1
            n_boxes += len(fd)
            infer_ms.append(fd.inference_ms)
            if args.preview:
                if writer is None:
                    writer = cv2.VideoWriter(str(out / "preview_raw.mp4"), cv2.VideoWriter_fourcc(*"mp4v"),
                                             src.fps / src.frame_stride, (frame.width, frame.height))
                writer.write(draw(frame.image.copy(), fd, args.display_conf, frame.scale))
    wall = time.perf_counter() - t0
    if writer is not None:
        writer.release()

    import torch

    info = {
        "video": src.info(),
        "detector": cfg.to_dict(),
        "device": det.device,
        "gpu": torch.cuda.get_device_name(0) if torch.cuda.is_available() else None,
        "frames": n_frames,
        "boxes": n_boxes,
        "mean_inference_ms": round(sum(infer_ms) / max(len(infer_ms), 1), 2),
        "end_to_end_fps": round(n_frames / wall, 2) if wall else None,
        "dropped_frames": src.dropped_frames,
        "read_errors": src.read_errors,
    }
    json.dump(info, open(out / "run_info.json", "w"), indent=2)
    print(json.dumps(info, indent=2))

    if args.preview:  # re-encode to H.264 so it plays in browsers / GitHub
        import shutil
        import subprocess

        if shutil.which("ffmpeg"):
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(out / "preview_raw.mp4"),
                            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out / "preview.mp4")], check=False)
            (out / "preview_raw.mp4").unlink(missing_ok=True)


if __name__ == "__main__":
    main()
