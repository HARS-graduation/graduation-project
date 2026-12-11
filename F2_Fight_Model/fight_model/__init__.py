"""HARS fight detection model package (Tasks F2.1-F2.4). This version: F2.2 clip input."""
from .config import PRESETS, ClipInputConfig, get_config
from .data import ClipLoader, ClipRecord, FightClipDataset, load_clips, missing_files
from .video import ClipReadError, decode_clip, iter_windows, probe, sample_indices

__all__ = [
    "PRESETS", "ClipInputConfig", "get_config",
    "ClipLoader", "ClipRecord", "FightClipDataset", "load_clips", "missing_files",
    "ClipReadError", "decode_clip", "iter_windows", "probe", "sample_indices",
]
