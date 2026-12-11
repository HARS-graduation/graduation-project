"""Pose input, used only if F1.5 picks a pose-based approach (Task F2.2).

Output for a clip: ``keypoints[T, M, 17, 3]`` with (x, y, confidence), x and y divided by
the frame width / height (0..1, so the source resolution does not matter), and
``mask[T, M]`` = True where a person is present. Persons keep the same slot across
frames by following their track id; the ``M`` slots go to the persons with the largest
total box area in the clip (the main actors, not far-away passers-by).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

NUM_KEYPOINTS = 17  # COCO keypoints, as produced by YOLO-pose


@dataclass
class FramePoses:
    """Persons found in one frame (all arrays have the same first dimension P)."""
    keypoints: np.ndarray            # [P, 17, 3] x, y in 0..1, confidence
    areas: np.ndarray                # [P] box area in 0..1 (fraction of the frame)
    track_ids: Optional[np.ndarray]  # [P] int, or None when tracking was not available


def assemble_pose(frames: Sequence[FramePoses], max_people: int = 4
                  ) -> Tuple[np.ndarray, np.ndarray]:
    T = len(frames)
    kp = np.zeros((T, max_people, NUM_KEYPOINTS, 3), np.float32)
    mask = np.zeros((T, max_people), bool)
    have_ids = all(f.track_ids is not None for f in frames if len(f.areas))
    if have_ids:
        total: Dict[int, float] = {}
        for f in frames:
            if f.track_ids is None:  # only frames with nobody in them
                continue
            for tid, a in zip(f.track_ids, f.areas):
                total[int(tid)] = total.get(int(tid), 0.0) + float(a)
        chosen = sorted(total, key=lambda t: (-total[t], t))[:max_people]
        slot = {tid: j for j, tid in enumerate(chosen)}
        for t, f in enumerate(frames):
            for p, tid in enumerate(f.track_ids if f.track_ids is not None else []):
                j = slot.get(int(tid))
                if j is not None:
                    kp[t, j] = f.keypoints[p]
                    mask[t, j] = True
    else:
        # no identities: rank persons inside each frame by box area
        for t, f in enumerate(frames):
            order = np.argsort(-np.asarray(f.areas), kind="stable")[:max_people]
            for j, p in enumerate(order):
                kp[t, j] = f.keypoints[p]
                mask[t, j] = True
    return kp, mask


class PoseExtractor:
    """YOLO-pose + BoT-SORT/ByteTrack ids on a list of RGB frames (needs ``ultralytics``)."""

    def __init__(self, weights: str = "yolo11n-pose.pt", conf: float = 0.25,
                 tracker: str = "bytetrack.yaml", device: Optional[str] = None):
        from ultralytics import YOLO  # imported here so the rest works without ultralytics
        self.model = YOLO(weights)
        self.conf = conf
        self.tracker = tracker
        self.device = device

    def _frame(self, rgb: np.ndarray, track: bool) -> FramePoses:
        bgr = np.ascontiguousarray(rgb[:, :, ::-1])
        kw = dict(conf=self.conf, classes=[0], verbose=False, device=self.device)
        res = (self.model.track(bgr, persist=True, tracker=self.tracker, **kw) if track
               else self.model.predict(bgr, **kw))[0]
        if res.keypoints is None or len(res.boxes) == 0:
            return FramePoses(np.zeros((0, NUM_KEYPOINTS, 3), np.float32), np.zeros(0), None)
        xyn = res.keypoints.xyn.cpu().numpy()
        kc = res.keypoints.conf
        kc = kc.cpu().numpy() if kc is not None else np.ones(xyn.shape[:2], np.float32)
        kps = np.concatenate([xyn, kc[..., None]], axis=-1).astype(np.float32)
        wh = res.boxes.xywhn.cpu().numpy()[:, 2:]
        areas = wh[:, 0] * wh[:, 1]
        ids = None
        if track:
            ids = (res.boxes.id.cpu().numpy().astype(int) if res.boxes.id is not None
                   else None)
        return FramePoses(kps, areas, ids)

    def extract(self, frames: np.ndarray, max_people: int = 4, track: bool = True
                ) -> Tuple[np.ndarray, np.ndarray]:
        """``frames[T, H, W, 3]`` RGB -> ``(keypoints[T, M, 17, 3], mask[T, M])``."""
        if track:
            # a new clip must not inherit track ids from the previous one
            self.model.predictor = None
        per_frame = [self._frame(f, track) for f in frames]
        return assemble_pose(per_frame, max_people)
