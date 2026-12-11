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
    max_groups: int = 3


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
    edges = [p for p, n in pair_frames.items() if n >= need]
    if not edges:
        return []

    parent: Dict[int, int] = {}

    def find(x: int) -> int:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in edges:
        parent[find(a)] = find(b)
    members: Dict[int, set] = {}
    for a, b in edges:
        members.setdefault(find(a), set()).update((a, b))

    groups = []
    for ids in members.values():
        near = set()
        for f in frames:
            present = {t.track_id: t.box for t in f.tracks if t.track_id in ids}
            pid = sorted(present)
            if any(are_close(present[pid[i]], present[pid[j]], cfg.near_factor)
                   for i in range(len(pid)) for j in range(i + 1, len(pid))):
                near.add(f.frame_id)
        # ROI from the frames where the group is close (where a fight would happen), not
        # from the whole window: walking towards each other would make the ROI much larger
        boxes = [t.box for f in frames if f.frame_id in near for t in f.tracks if t.track_id in ids]
        union = (min(b[0] for b in boxes), min(b[1] for b in boxes),
                 max(b[2] for b in boxes), max(b[3] for b in boxes))
        groups.append(RoiGroup(tuple(sorted(ids)), expand_box(union, W, H, cfg.margin, cfg.square),
                               len(near)))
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
    if groups:
        return [(g, loader.frames_to_input(window.crop(g.box, cfg.quality_short_side), train=False))
                for g in groups]
    if fallback == "skip":
        return []
    if fallback == "people":
        box = people_box(in_win, roi_cfg)
        if box is not None:
            return [(None, loader.frames_to_input(window.crop(box, cfg.quality_short_side), train=False))]
        return [(None, loader.frames_to_input(window.frames, train=False))]
    if fallback == "full":
        return [(None, loader.frames_to_input(window.frames, train=False))]
    raise ValueError(f"fallback must be 'skip', 'people' or 'full', got {fallback!r}")
