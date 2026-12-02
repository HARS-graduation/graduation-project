"""Person detector (Tasks 2.1 and 2.3).

Wraps a pretrained COCO detector (YOLO11 or RT-DETR, through Ultralytics) and
returns only people, as ``FrameDetections`` (see ``schema.py``).

Why the defaults are what they are:

- **Pretrained, no training.** "Training from scratch" is in the Backlog
  (outside the Core). COCO already contains the ``person`` class (id 0).
- **``conf`` is the *output* threshold, and it is lower than the baseline
  (0.20 instead of 0.25).** BoT-SORT / ByteTrack use two confidence levels:
  boxes above ``track_high_thresh`` (0.25) start and update tracks, and boxes
  between ``track_low_thresh`` (0.10) and ``track_high_thresh`` are used in a
  *second* association step to keep existing tracks alive through occlusion.
  With conf = 0.25 that second step never gets any input. Measured on palace
  (README 4.3): 0.20 keeps IDF1 and ID switches the same as 0.25 and cuts
  fragmentations 50 -> 44; 0.10 lowers IDF1 (0.773 -> 0.722), so it is not used.
  Consumers that want "confident boxes only" (e.g. a dashboard) call
  ``FrameDetections.filter(min_confidence=...)``.
- **Boxes are in original-frame pixels.** Ultralytics letterboxes the frame
  to ``imgsz`` and maps boxes back. If ``VideoSource`` downscaled the frame
  (``max_width``), we undo that scale here too.
- **NMS IoU is set explicitly (0.5).** The Ultralytics default changed between
  versions (predict now defaults to 0.5, older versions used 0.7), and the
  baseline (Tasks 1.3 / 3.1) did not pass it, so it got the library default.
  Writing it explicitly keeps our detections identical to the baseline's and
  stops a library upgrade from silently changing results.
- **No size filter by default.** The 80 px height filter used in Tasks 1.3 and
  3.1 exists because the GT does not label far-away people; it is an
  *evaluation* rule, not a property of the detector. It is available as
  ``min_box_height`` if the team decides to apply it in production.
"""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterable, List, Optional, Union

import numpy as np

from .schema import PERSON_CLASS_ID, Detection, FrameDetections
from .video_source import Frame


@dataclass
class DetectorConfig:
    model: str = "yolo11m.pt"  # see results/model_selection.md for why
    conf: float = 0.20  # output threshold; chosen in the Task 2.4 threshold experiment (README 4.3)
    iou: float = 0.50  # NMS IoU; = what YOLO.track/predict use by default in the pinned Ultralytics version
    imgsz: int = 640  # network input size (longest side)
    device: Optional[str] = None  # None = auto (GPU if available)
    half: bool = False  # FP16, GPU only
    max_det: int = 300
    min_box_height: float = 0.0  # px in original frame; 0 = keep everything
    classes: List[int] = field(default_factory=lambda: [PERSON_CLASS_ID])

    @classmethod
    def from_yaml(cls, path: Union[str, Path]) -> "DetectorConfig":
        import yaml

        with open(path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        data = data.get("detector", data)
        unknown = set(data) - set(cls.__dataclass_fields__)
        if unknown:
            raise ValueError(f"Unknown detector config keys: {sorted(unknown)}")
        return cls(**data)

    def to_dict(self) -> dict:
        return asdict(self)


def _load_model(name: str):
    """RT-DETR and YOLO need different Ultralytics classes."""
    if "rtdetr" in Path(name).name.lower():
        from ultralytics import RTDETR

        return RTDETR(name)
    from ultralytics import YOLO

    return YOLO(name)


class PersonDetector:
    """``detector.detect(frame) -> FrameDetections``."""

    def __init__(self, config: Optional[DetectorConfig] = None):
        self.config = config or DetectorConfig()
        self.model = _load_model(self.config.model)
        self.device = self.config.device
        if self.device is None:
            import torch

            self.device = "0" if torch.cuda.is_available() else "cpu"
        self._half = bool(self.config.half and self.device != "cpu")
        self._warmed_up = False

    # -------------------------------------------------------------- helpers
    def _predict(self, images: List[np.ndarray]):
        c = self.config
        kwargs = dict(conf=c.conf, iou=c.iou, imgsz=c.imgsz, device=self.device,
                      max_det=c.max_det, classes=c.classes, verbose=False)
        if self._half:  # only pass it when used: 'half' is deprecated in recent Ultralytics
            kwargs["half"] = True
        return self.model.predict(images, **kwargs)

    def warmup(self, shape=(720, 1280, 3)) -> None:
        """First inference is slow (CUDA init / graph build); keep it out of FPS numbers."""
        self._predict([np.zeros(shape, dtype=np.uint8)])
        self._warmed_up = True

    def _to_frame_detections(self, frame: Frame, result, inference_ms: float) -> FrameDetections:
        boxes = result.boxes
        dets: List[Detection] = []
        if boxes is not None and len(boxes):
            xyxy = boxes.xyxy.cpu().numpy().astype(np.float64)
            conf = boxes.conf.cpu().numpy()
            cls = boxes.cls.cpu().numpy().astype(int)
            inv = 1.0 / frame.scale
            oh, ow = round(frame.height * inv), round(frame.width * inv)
            for (x1, y1, x2, y2), s, k in zip(xyxy, conf, cls):
                x1, y1, x2, y2 = x1 * inv, y1 * inv, x2 * inv, y2 * inv
                # clip to the frame: boxes partly outside the image are common at the edges
                x1, x2 = max(0.0, x1), min(float(ow), x2)
                y1, y2 = max(0.0, y1), min(float(oh), y2)
                if x2 <= x1 or y2 <= y1:
                    continue
                if (y2 - y1) < self.config.min_box_height:
                    continue
                dets.append(Detection(float(x1), float(y1), float(x2), float(y2), float(s), int(k)))
        dets.sort(key=lambda d: d.confidence, reverse=True)
        return FrameDetections(
            camera_id=frame.camera_id, frame_id=frame.frame_id, timestamp_ms=frame.timestamp_ms,
            frame_width=round(frame.width / frame.scale), frame_height=round(frame.height / frame.scale),
            detections=dets, wallclock_utc=frame.wallclock_utc, inference_ms=inference_ms,
        )

    # ------------------------------------------------------------------ API
    def detect(self, frame: Frame) -> FrameDetections:
        return self.detect_batch([frame])[0]

    def detect_batch(self, frames: List[Frame]) -> List[FrameDetections]:
        if not frames:
            return []
        if not self._warmed_up:
            self.warmup(frames[0].image.shape)
        t0 = time.perf_counter()
        results = self._predict([f.image for f in frames])
        per_frame_ms = (time.perf_counter() - t0) * 1000.0 / len(frames)
        return [self._to_frame_detections(f, r, per_frame_ms) for f, r in zip(frames, results)]

    def run(self, frames: Iterable[Frame], batch_size: int = 1) -> Iterable[FrameDetections]:
        """Stream detections over an iterable of frames."""
        buf: List[Frame] = []
        for fr in frames:
            buf.append(fr)
            if len(buf) >= batch_size:
                yield from self.detect_batch(buf)
                buf = []
        if buf:
            yield from self.detect_batch(buf)
