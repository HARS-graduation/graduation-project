"""Reading the F1.3 split files and turning clips into model input (Task F2.2).

``FightClipDataset`` follows the PyTorch map-style dataset protocol (``__len__`` and
``__getitem__``) but does not import torch: ``torch.utils.data.DataLoader`` accepts it as
is and its default collate turns the NumPy arrays into tensors.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import numpy as np

from .config import ClipInputConfig
from .transforms import normalize, spatial_pipeline
from .video import decode_clip, sample_indices

LABELS = {"non_fight": 0, "fight": 1}
"""``uncertain`` is not a training label (F1.1 section 2): those rows are dropped."""

REQUIRED_COLUMNS = ("clip_id", "label", "clip_path")


@dataclass
class ClipRecord:
    clip_id: str
    path: str
    label: int
    split: str = ""
    group_id: str = ""
    negative_subtype: str = ""
    source_dataset: str = ""
    extra: Dict[str, str] = field(default_factory=dict)


def rebase_path(path: str, old_prefix: Optional[str], new_prefix: Optional[str]) -> str:
    """Replace the machine-specific prefix of ``clip_path``.

    F1.3 wrote Colab paths (``/content/RWF-2000/...``); on another machine, or with the data
    on Google Drive, give the old and the new prefix.
    """
    if old_prefix and new_prefix and path.startswith(old_prefix):
        return str(Path(new_prefix) / path[len(old_prefix):].lstrip("/\\"))
    return path


def load_clips(csv_path: str, splits: Optional[Sequence[str]] = None,
               old_prefix: Optional[str] = None, new_prefix: Optional[str] = None,
               keep_uncertain: bool = False) -> List[ClipRecord]:
    """Read ``clips_*_split*.csv`` from F1.3.

    ``splits`` keeps only those values of the ``split`` column (e.g. ``["train"]``).
    Raises ``ValueError`` on a missing column, an unknown label or a duplicate clip id.
    """
    records: List[ClipRecord] = []
    seen = set()
    with open(csv_path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        missing = [c for c in REQUIRED_COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"{csv_path}: missing columns {missing}")
        for row in reader:
            label = (row.get("label") or "").strip()
            if label == "uncertain" and not keep_uncertain:
                continue
            if label not in LABELS and label != "uncertain":
                raise ValueError(f"{csv_path}: unknown label {label!r} for clip {row['clip_id']}")
            split = (row.get("split") or "").strip()
            if splits is not None and split not in splits:
                continue
            cid = row["clip_id"]
            if cid in seen:
                raise ValueError(f"{csv_path}: duplicate clip_id {cid}")
            seen.add(cid)
            known = {"clip_id", "clip_path", "label", "split", "group_id",
                     "negative_subtype", "source_dataset"}
            records.append(ClipRecord(
                clip_id=cid,
                path=rebase_path(row["clip_path"], old_prefix, new_prefix),
                label=LABELS.get(label, -1),
                split=split,
                group_id=row.get("group_id", "") or "",
                negative_subtype=row.get("negative_subtype", "") or "",
                source_dataset=row.get("source_dataset", "") or "",
                extra={k: v for k, v in row.items() if k not in known},
            ))
    return records


def missing_files(records: Sequence[ClipRecord]) -> List[str]:
    return [r.path for r in records if not Path(r.path).is_file()]


class ClipLoader:
    """clip file -> model input. One object, used for training, evaluation and inference."""

    def __init__(self, cfg: ClipInputConfig):
        self.cfg = cfg

    def frames_to_input(self, frames: np.ndarray, train: bool,
                        rng: Optional[np.random.Generator] = None) -> np.ndarray:
        """Quality-resolution frames ``[N, H, W, 3]`` -> float32 input.

        Returns one view ``[C, T, H, W]`` (or ``[T, C, H, W]``) when there is one view,
        else ``[V, ...]`` with V = temporal views x spatial crops (evaluation with
        ``eval_views`` > 1 or ``eval_crops`` = 3). F2.3 averages the scores of the views.
        """
        if train and rng is None:
            rng = np.random.default_rng()
        views = self.view_indices(len(frames), train, rng)
        return self.views_to_input([frames[idx] for idx in views], train, rng)

    def view_indices(self, n_frames: int, train: bool,
                     rng: Optional[np.random.Generator] = None) -> List[np.ndarray]:
        """Which frames each view uses (lets a caller decode only those frames)."""
        cfg = self.cfg
        return sample_indices(n_frames, cfg.num_frames, cfg.sampling, cfg.frame_stride,
                              train=train, rng=rng, eval_views=cfg.eval_views)

    def views_to_input(self, view_clips: Sequence[np.ndarray], train: bool,
                       rng: Optional[np.random.Generator] = None) -> np.ndarray:
        """Already-sampled clips (one ``[T, H, W, 3]`` per view) -> model input."""
        cfg = self.cfg
        if train and rng is None:
            rng = np.random.default_rng()
        out = []
        for clip in view_clips:
            clip = spatial_pipeline(clip, cfg, train, rng)
            crops = clip if clip.ndim == 5 else clip[None]
            out.extend(normalize(c, cfg.mean, cfg.std, cfg.layout) for c in crops)
        return out[0] if len(out) == 1 else np.stack(out)

    def load(self, path: str, train: bool, rng: Optional[np.random.Generator] = None,
             crop_borders: Optional[bool] = None) -> np.ndarray:
        """``crop_borders=None`` follows the config; pass False for cached clips (already cut)."""
        cb = self.cfg.crop_black_borders if crop_borders is None else crop_borders
        frames, _ = decode_clip(path, self.cfg.quality_short_side, self.cfg.max_clip_seconds,
                                crop_borders=cb)
        return self.frames_to_input(frames, train, rng)


class FightClipDataset:
    """Map-style dataset: item ``i`` -> ``{"video", "label", "clip_id", "index"}``.

    Randomness: with ``seed=None`` every call draws fresh OS entropy, so DataLoader workers
    never repeat each other's augmentation. With a seed, augmentation depends on
    (seed, epoch, index); call ``set_epoch`` once per epoch.
    """

    def __init__(self, records: Sequence[ClipRecord], cfg: ClipInputConfig,
                 train: bool, seed: Optional[int] = None):
        self.records = list(records)
        self.loader = ClipLoader(cfg)
        self.train = train
        self.seed = seed
        self.epoch = 0

    def set_epoch(self, epoch: int) -> None:
        self.epoch = int(epoch)

    def __len__(self) -> int:
        return len(self.records)

    def _rng(self, index: int) -> Optional[np.random.Generator]:
        if not self.train:
            return None
        if self.seed is None:
            return np.random.default_rng()
        return np.random.default_rng([self.seed, self.epoch, index])

    def __getitem__(self, index: int) -> dict:
        r = self.records[index]
        cached = "cache_codec" in r.extra   # rows of clips_cached.csv: bars already cut
        video = self.loader.load(r.path, self.train, self._rng(index),
                                 crop_borders=False if cached else None)
        return {"video": video, "label": r.label, "clip_id": r.clip_id, "index": index}

    def labels(self) -> np.ndarray:
        return np.array([r.label for r in self.records])

    def class_counts(self) -> Dict[str, int]:
        y = self.labels()
        return {name: int((y == v).sum()) for name, v in LABELS.items()}
