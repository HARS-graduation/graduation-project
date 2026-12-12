"""Person-centred regions of interest (ROI) for fight clips (Task F2.2, option for F1.5).

Problem it solves: college cameras are high and wide. Shrinking the whole 1080p frame to
240 px turns a 100 px person into ~22 px, and a centre crop drops half of a 16:9 frame.
Here the existing detection + tracking output (Task 2 / 3, ``tracking.jsonl``) says where
the people are; the clip is cut around **people who are close to each other** from the
original full-resolution frames, and only then resized to the 240 px quality side.

- The resolution shortcut stays closed: every ROI goes through the same 240 px bottleneck.
- A window with no close pair of people has no group; the caller decides (whole frame,
  or skip the window and save compute).
- Each group carries its ``track_ids``: the people a fight alert is about (F3.3).

Box format everywhere: ``x1, y1, x2, y2`` in original-frame pixels (same as tracking.jsonl).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

import numpy as np

from .video import crop_box, resize_short_side, to_rgb
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

Box = Tuple[float, float, float, float]


@dataclass
class TrackBox:
    track_id: int
    box: Box
    confidence: float = 1.0


@dataclass
class TrackFrame:
    frame_id: int                 # 1-based, as in tracking.jsonl
    width: int
    height: int
    tracks: List[TrackBox] = field(default_factory=list)


@dataclass(frozen=True)
class RoiConfig:
    near_factor: float = 1.0
    """Two people are 'close' when the distance between their box centres is at most
    ``near_factor`` x the mean of their box heights (about one body length)."""
    min_near_frames: int = 3
    min_near_fraction: float = 0.10
    """A pair counts only if it is close in at least max(min_near_frames,
    min_near_fraction x frames in the window) frames (filters people just walking past)."""
    margin: float = 0.25
    """ROI grows by this fraction of its size on every side (arms, legs, context)."""
    square: bool = True
    """Make the ROI square (inside the frame when possible) so the later crop loses nothing."""
    min_box_height: float = 0.0
    """Ignore boxes shorter than this (px); 0 keeps all."""
    max_groups: int = 4
    merge_iou: float = 0.3
    """Close pairs whose boxes overlap at least this much are merged into one group
    (A-B and B-C in the same fight)."""
    max_group_size: float = 4.0
    """A merged group may not grow wider or taller than this x the mean person height.
    Without this limit a crowd chains into one group covering half the frame."""


@dataclass
class RoiGroup:
    track_ids: Tuple[int, ...]
    box: Tuple[int, int, int, int]
    near_frames: int
    """Frames in which at least one pair of this group was close (used for ranking)."""

    def to_dict(self) -> dict:
        return {"track_ids": list(self.track_ids), "box": list(self.box),
                "near_frames": self.near_frames}


# ---------------------------------------------------------------- tracking.jsonl
def parse_tracking_line(obj: dict) -> TrackFrame:
    tracks = [TrackBox(int(t["track_id"]), tuple(float(v) for v in t["bbox"]),
                       float(t.get("confidence", 1.0)))
              for t in obj.get("tracks", []) if t.get("class_name", "person") == "person"]
    return TrackFrame(int(obj["frame_id"]), int(obj["frame_width"]), int(obj["frame_height"]), tracks)


def load_tracking_jsonl(path: str) -> List[TrackFrame]:
    """Read the tracking output of ``ml/Task_2_Person_Detection/scripts/run_pipeline.py``."""
    frames = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                frames.append(parse_tracking_line(json.loads(line)))
    return frames


def frames_in_window(frames: Sequence[TrackFrame], start_s: float, end_s: float,
                     fps: float) -> List[TrackFrame]:
    """Tracking frames whose time (frame_id - 1) / fps is inside [start_s, end_s)."""
    return [f for f in frames if start_s <= (f.frame_id - 1) / fps < end_s]


# ---------------------------------------------------------------- geometry
def _center(b: Box) -> Tuple[float, float]:
    return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2


def _height(b: Box) -> float:
    return max(0.0, b[3] - b[1])


def _iou(a: Box, b: Box) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def scale_box(box, from_size: Tuple[int, int], to_size: Tuple[int, int]) -> Tuple[int, int, int, int]:
    """Map a box from tracking coordinates (frame_width x frame_height in tracking.jsonl)
    to the pixels of the video actually decoded (they differ when tracking ran on a resized
    copy, e.g. palace: tracking 848x464, video 1280x720)."""
    sx, sy = to_size[0] / from_size[0], to_size[1] / from_size[1]
    x1, y1, x2, y2 = box
    return (max(0, int(round(x1 * sx))), max(0, int(round(y1 * sy))),
            min(to_size[0], int(round(x2 * sx))), min(to_size[1], int(round(y2 * sy))))


def are_close(a: Box, b: Box, near_factor: float) -> bool:
    (ax, ay), (bx, by) = _center(a), _center(b)
    ref = (_height(a) + _height(b)) / 2
    return ref > 0 and ((ax - bx) ** 2 + (ay - by) ** 2) ** 0.5 <= near_factor * ref


def expand_box(box: Box, width: int, height: int, margin: float,
               square: bool) -> Tuple[int, int, int, int]:
    x1, y1, x2, y2 = box
    w, h = x2 - x1, y2 - y1
    x1, x2 = x1 - margin * w, x2 + margin * w
    y1, y2 = y1 - margin * h, y2 + margin * h
    if square:
        side = int(round(min(max(x2 - x1, y2 - y1), width, height)))
        cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
        # integer square, slid back inside the frame instead of cut (keeps it square)
        x1 = int(round(min(max(cx - side / 2, 0), width - side)))
        y1 = int(round(min(max(cy - side / 2, 0), height - side)))
        return x1, y1, x1 + side, y1 + side
    x1, y1 = max(0, int(round(x1))), max(0, int(round(y1)))
    x2, y2 = min(width, int(round(x2))), min(height, int(round(y2)))
    return x1, y1, x2, y2


# ---------------------------------------------------------------- grouping
def find_groups(frames: Sequence[TrackFrame], cfg: RoiConfig = RoiConfig()) -> List[RoiGroup]:
    """Groups of people who stay close to each other during the window, best first."""
    if not frames:
        return []
    W, H = frames[0].width, frames[0].height
    pair_frames: Dict[Tuple[int, int], int] = {}
    for f in frames:
        boxes = [t for t in f.tracks if _height(t.box) >= cfg.min_box_height]
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                a, b = boxes[i], boxes[j]
                if a.track_id != b.track_id and are_close(a.box, b.box, cfg.near_factor):
                    key = (min(a.track_id, b.track_id), max(a.track_id, b.track_id))
                    pair_frames[key] = pair_frames.get(key, 0) + 1

    need = max(cfg.min_near_frames, int(round(cfg.min_near_fraction * len(frames))))
    pairs = sorted((p for p, n in pair_frames.items() if n >= need),
                   key=lambda p: (-pair_frames[p], p))
    if not pairs:
        return []

    by_frame = [{t.track_id: t.box for t in f.tracks} for f in frames]

    def near_frames_of(ids) -> set:
        out = set()
        for f, present in zip(frames, by_frame):
            pid = sorted(i for i in ids if i in present)
            if any(are_close(present[pid[i]], present[pid[j]], cfg.near_factor)
                   for i in range(len(pid)) for j in range(i + 1, len(pid))):
                out.add(f.frame_id)
        return out

    def raw_box(ids, near) -> Tuple[Box, float]:
        # box around the group in the frames where it is close (where a fight would
        # happen): walking towards each other would otherwise make the ROI much larger
        boxes = [present[i] for f, present in zip(frames, by_frame) if f.frame_id in near
                 for i in ids if i in present]
        union = (min(b[0] for b in boxes), min(b[1] for b in boxes),
                 max(b[2] for b in boxes), max(b[3] for b in boxes))
        return union, sum(_height(b) for b in boxes) / len(boxes)

    # greedy: strongest pair first; merge into an existing group when the boxes overlap
    # and the merged group stays person-sized (no chaining through a crowd)
    built: List[dict] = []
    for a, b in pairs:
        ids = {a, b}
        near = near_frames_of(ids)
        box, h = raw_box(ids, near)
        for g in built:
            if _iou(g["box"], box) >= cfg.merge_iou or ids & g["ids"]:
                m_ids = g["ids"] | ids
                m_near = near_frames_of(m_ids)
                m_box, m_h = raw_box(m_ids, m_near)
                if max(m_box[2] - m_box[0], m_box[3] - m_box[1]) <= cfg.max_group_size * m_h:
                    g.update(ids=m_ids, near=m_near, box=m_box, h=m_h)
                    break
                if ids & g["ids"]:
                    continue  # too big to merge; keep this pair as its own group
        else:
            built.append(dict(ids=ids, near=near, box=box, h=h))
            continue

    groups = []
    for g in built:
        groups.append(RoiGroup(tuple(sorted(g["ids"])),
                               expand_box(g["box"], W, H, cfg.margin, cfg.square), len(g["near"])))
    # a pair fully inside a bigger group adds nothing
    groups = [g for g in groups if not any(set(g.track_ids) < set(o.track_ids) for o in groups)]
    groups.sort(key=lambda g: (-g.near_frames, -len(g.track_ids), g.track_ids))
    return groups[: cfg.max_groups]


def full_frame_box(width: int, height: int) -> Tuple[int, int, int, int]:
    return 0, 0, int(width), int(height)


def people_box(frames: Sequence[TrackFrame], cfg: RoiConfig = RoiConfig()
               ) -> Optional[Tuple[int, int, int, int]]:
    """ROI around everybody seen in the window (fallback when no group is found).

    Used instead of the whole frame for training clips without a group: otherwise
    "zoomed crop" would mean fight and "whole frame" non-fight, a new shortcut.
    None when nobody was detected.
    """
    boxes = [t.box for f in frames for t in f.tracks if _height(t.box) >= cfg.min_box_height]
    if not frames or not boxes:
        return None
    union = (min(b[0] for b in boxes), min(b[1] for b in boxes),
             max(b[2] for b in boxes), max(b[3] for b in boxes))
    return expand_box(union, frames[0].width, frames[0].height, cfg.margin, cfg.square)


# ---------------------------------------------------------------- inference helper (F3.4)
def window_inputs(window, track_frames: Sequence[TrackFrame], fps: float, loader,
                  roi_cfg: RoiConfig = RoiConfig(), fallback: str = "full"):
    """Model inputs for one sliding window, one per group of close people.

    ``window`` comes from ``iter_windows(..., keep_full=True)``; ``track_frames`` is the
    tracking output of the same video. Returns a list of ``(group, input)``:
    ``group`` is a ``RoiGroup`` (its ``track_ids`` go into the fight event, F3.1 / F3.3) or
    ``None`` for a fallback input. Fallbacks when nobody is close: ``"skip"`` returns ``[]``
    (a fight needs two people close together: nothing to run, saves GPU; recommended for
    live cameras), ``"people"`` crops around everybody seen, ``"full"`` uses the whole
    frame. The window score is the maximum over the returned inputs.
    """
    cfg = loader.cfg
    in_win = frames_in_window(track_frames, window.start_s, window.end_s, fps)
    groups = find_groups(in_win, roi_cfg)

    def to_video(box):
        if not in_win or window.full_size is None:
            return box
        return scale_box(box, (in_win[0].width, in_win[0].height), window.full_size)

    # decode only the frames the model uses (e.g. 16 of 150), once, for every crop
    views = loader.view_indices(len(window.frames), train=False)
    needed = sorted({int(i) for v in views for i in v})
    decoded = window.decode_full(needed) if (groups or fallback == "people") else {}

    def roi_input(box):
        box = to_video(box)
        cut = {i: resize_short_side(to_rgb(crop_box(decoded[i], box)), cfg.quality_short_side)
               for i in needed}
        return loader.views_to_input([np.stack([cut[int(i)] for i in v]) for v in views], train=False)

    if groups:
        return [(g, roi_input(g.box)) for g in groups]
    if fallback == "skip":
        return []
    if fallback == "people":
        box = people_box(in_win, roi_cfg)
        if box is not None:
            return [(None, roi_input(box))]
        return [(None, loader.frames_to_input(window.frames, train=False))]
    if fallback == "full":
        return [(None, loader.frames_to_input(window.frames, train=False))]
    raise ValueError(f"fallback must be 'skip', 'people' or 'full', got {fallback!r}")
