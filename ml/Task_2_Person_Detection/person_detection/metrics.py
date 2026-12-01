"""Detection metrics against the MOT ground truth (``gt.txt`` from Task 1.2).

Matching follows the PASCAL VOC / COCO convention for AP: within each frame,
predictions are taken in descending confidence and each one is matched to the
unmatched GT box with the highest IoU, if that IoU >= ``iou_thr`` (0.5, the
same threshold as Tasks 1.2 and 1.3).

Reported:
- **AP50**: area under the precision-recall curve (all-point interpolation).
  Threshold-independent, so it compares models fairly.
- **Precision / Recall / F1 at a given confidence threshold**, and the
  threshold that maximizes F1.
- **Recall at the tracker's low threshold**: how many GT people are even
  *visible* to the tracker. A person the detector misses can never be tracked.
"""
from __future__ import annotations

from typing import Dict, Iterable, List, Optional

import numpy as np
import pandas as pd


def load_mot(path: str, min_height: float = 0.0) -> pd.DataFrame:
    """Load a MOT file (GT or predictions) as columns frame,id,x,y,w,h,conf."""
    df = pd.read_csv(path, header=None, usecols=range(7), names=["frame", "id", "x", "y", "w", "h", "conf"])
    if min_height:
        df = df[df.h >= min_height]
    return df.reset_index(drop=True)


def iou_xywh(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Pairwise IoU between ``(N,4)`` and ``(M,4)`` boxes in x,y,w,h."""
    if len(a) == 0 or len(b) == 0:
        return np.zeros((len(a), len(b)))
    ax2, ay2 = a[:, 0] + a[:, 2], a[:, 1] + a[:, 3]
    bx2, by2 = b[:, 0] + b[:, 2], b[:, 1] + b[:, 3]
    iw = np.clip(np.minimum(ax2[:, None], bx2[None]) - np.maximum(a[:, 0][:, None], b[:, 0][None]), 0, None)
    ih = np.clip(np.minimum(ay2[:, None], by2[None]) - np.maximum(a[:, 1][:, None], b[:, 1][None]), 0, None)
    inter = iw * ih
    union = (a[:, 2] * a[:, 3])[:, None] + (b[:, 2] * b[:, 3])[None] - inter
    return np.where(union > 0, inter / np.maximum(union, 1e-9), 0.0)


def match_detections(gt: pd.DataFrame, pred: pd.DataFrame, iou_thr: float = 0.5) -> pd.DataFrame:
    """Return ``pred`` with a boolean ``tp`` column (greedy, by confidence, per frame)."""
    pred = pred.sort_values("conf", ascending=False).reset_index(drop=True)
    tp = np.zeros(len(pred), dtype=bool)
    gt_by_frame = {f: g[["x", "y", "w", "h"]].to_numpy(float) for f, g in gt.groupby("frame")}
    for f, idx in pred.groupby("frame").groups.items():
        g = gt_by_frame.get(f)
        if g is None or len(g) == 0:
            continue
        idx = sorted(idx)  # already confidence-ordered because pred is sorted
        ious = iou_xywh(pred.loc[idx, ["x", "y", "w", "h"]].to_numpy(float), g)
        used = np.zeros(len(g), dtype=bool)
        for row, i in enumerate(idx):
            cand = np.where(used, -1.0, ious[row])
            j = int(np.argmax(cand))
            if cand[j] >= iou_thr:
                used[j] = True
                tp[i] = True
    pred = pred.copy()
    pred["tp"] = tp
    return pred


def average_precision(matched: pd.DataFrame, n_gt: int) -> float:
    """All-point interpolated AP from a confidence-sorted, matched prediction table."""
    if n_gt == 0 or len(matched) == 0:
        return 0.0
    m = matched.sort_values("conf", ascending=False)
    tp = m.tp.to_numpy().astype(float)
    ctp, cfp = np.cumsum(tp), np.cumsum(1 - tp)
    recall = ctp / n_gt
    precision = ctp / np.maximum(ctp + cfp, 1e-9)
    mrec = np.concatenate([[0.0], recall, [recall[-1]]])
    mpre = np.concatenate([[1.0], precision, [0.0]])
    mpre = np.maximum.accumulate(mpre[::-1])[::-1]
    i = np.where(mrec[1:] != mrec[:-1])[0]
    return float(np.sum((mrec[i + 1] - mrec[i]) * mpre[i + 1]))


def prf_at(matched: pd.DataFrame, n_gt: int, thr: float) -> Dict[str, float]:
    sel = matched[matched.conf >= thr]
    tp = int(sel.tp.sum())
    fp = int(len(sel) - tp)
    fn = int(n_gt - tp)
    p = tp / max(tp + fp, 1)
    r = tp / max(n_gt, 1)
    f1 = 2 * p * r / max(p + r, 1e-9)
    return {"threshold": thr, "TP": tp, "FP": fp, "FN": fn, "precision": p, "recall": r, "f1": f1}


def evaluate_detections(
    gt: pd.DataFrame,
    pred: pd.DataFrame,
    iou_thr: float = 0.5,
    thresholds: Optional[Iterable[float]] = None,
) -> Dict[str, object]:
    """Full detection report. ``pred`` must already respect the same size filter as ``gt``."""
    n_gt = len(gt)
    matched = match_detections(gt, pred, iou_thr)
    thresholds = list(thresholds) if thresholds is not None else [round(t, 2) for t in np.arange(0.05, 0.96, 0.05)]
    curve = pd.DataFrame([prf_at(matched, n_gt, t) for t in thresholds])
    best = curve.loc[curve.f1.idxmax()].to_dict()
    return {
        "n_gt": n_gt,
        "AP50": average_precision(matched, n_gt),
        "best_f1": best,
        "curve": curve,
        "matched": matched,
    }


def frames_to_mot_df(frames: Iterable) -> pd.DataFrame:
    """Convert a list of ``FrameDetections`` to the MOT-style DataFrame used above."""
    rows: List[list] = []
    for fd in frames:
        for d in fd.detections:
            x, y, w, h = d.xywh
            rows.append([fd.frame_id, -1, x, y, w, h, d.confidence])
    return pd.DataFrame(rows, columns=["frame", "id", "x", "y", "w", "h", "conf"])
