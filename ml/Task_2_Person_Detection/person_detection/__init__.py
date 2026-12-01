"""HARS person detection module (Tasks 2.1 - 2.5)."""
from .schema import PERSON_CLASS_ID, Detection, FrameDetections
from .video_source import Frame, VideoSource

__all__ = [
    "PERSON_CLASS_ID", "Detection", "FrameDetections", "Frame", "VideoSource",
    "DetectorConfig", "PersonDetector",
]


def __getattr__(name):
    # The detector imports torch/ultralytics; load it lazily so the schema and
    # video code can be used (and tested) without those heavy dependencies.
    if name in ("DetectorConfig", "PersonDetector"):
        from . import detector

        return getattr(detector, name)
    raise AttributeError(name)
