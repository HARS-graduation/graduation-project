"""Clip-level metrics for training and threshold choice (F2.4).

Same rules as F1.4 (``evaluate_fight.py``): positive = fight, and the operating threshold is
the one with the lowest false-positive rate that keeps recall >= 0.80 (F1.1 section 6).
F1.4's script stays the official evaluation; this module is for model selection during
training and must agree with it.
"""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence

import numpy as np

from .shortcut import roc_auc

RECALL_TARGET = 0.80


def at_threshold(scores: Sequence[float], labels: Sequence[int], thr: float) -> Dict[str, float]:
    s, y = np.asarray(scores, float), np.asarray(labels, int)
    pred = s >= thr
    tp = int((pred & (y == 1)).sum()); fp = int((pred & (y == 0)).sum())
    fn = int((~pred & (y == 1)).sum()); tn = int((~pred & (y == 0)).sum())
    prec = tp / (tp + fp) if tp + fp else float("nan")
    rec = tp / (tp + fn) if tp + fn else float("nan")
    f1 = 2 * prec * rec / (prec + rec) if tp else 0.0
    return {"threshold": float(thr), "precision": prec, "recall": rec, "f1": f1,
            "fpr": fp / (fp + tn) if fp + tn else float("nan"),
            "accuracy": (tp + tn) / len(y), "tp": tp, "fp": fp, "fn": fn, "tn": tn}


F14_GRID = [k / 20 for k in range(1, 20)]
"""Thresholds tried by F1.4 evaluate_fight.py (0.05 ... 0.95). Using the same grid keeps the
threshold chosen here identical to the one the official evaluation reports."""


def sweep(scores, labels, grid: Sequence[float] = F14_GRID) -> List[Dict[str, float]]:
    return [at_threshold(scores, labels, t) for t in grid]


def threshold_for_recall(scores, labels, target: float = RECALL_TARGET) -> Optional[Dict[str, float]]:
    """Lowest FPR with recall >= target (ties: higher threshold). None if never reached."""
    ok = [m for m in sweep(scores, labels) if m["recall"] >= target]
    if not ok:
        return None
    return min(ok, key=lambda m: (m["fpr"], -m["threshold"]))


def auc_by_group(scores, labels, groups) -> Dict[str, Dict[str, float]]:
    """AUC inside each group (e.g. source-resolution bins): a model that only learned the
    resolution would drop to ~0.5 inside every bin."""
    out = {}
    s, y, g = np.asarray(scores, float), np.asarray(labels, int), np.asarray(groups)
    for name in sorted(set(g.tolist())):
        m = g == name
        out[str(name)] = {"n": int(m.sum()), "n_fight": int((y[m] == 1).sum()),
                          "auc": roc_auc(s[m], y[m])}
    return out


def height_bin(h) -> str:
    try:
        h = float(h)
    except (TypeError, ValueError):
        return "unknown"
    return "<=240" if h <= 240 else ("241-480" if h <= 480 else ">480")


def log_loss(scores, labels) -> float:
    p = np.clip(np.asarray(scores, float), 1e-6, 1 - 1e-6)
    y = np.asarray(labels, float)
    return float(-(y * np.log(p) + (1 - y) * np.log(1 - p)).mean())


def summary(scores, labels) -> Dict[str, float]:
    best = threshold_for_recall(scores, labels)
    return {"auc": roc_auc(scores, labels), "log_loss": log_loss(scores, labels),
            "at_0.5": at_threshold(scores, labels, 0.5),
            "recall_target": RECALL_TARGET, "at_recall_target": best}
