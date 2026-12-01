"""Tracking metrics with motmetrics, same settings as Task 1.3 (IoU 0.5).

Note: ``iou_matrix(max_iou=...)`` takes a maximum *distance* (1 - IoU), hence ``1 - iou_thr``.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

if not hasattr(np, "asfarray"):  # motmetrics still calls np.asfarray, removed in NumPy 2
    np.asfarray = lambda a, dtype=float: np.asarray(a, dtype=dtype)

import motmetrics as mm  # noqa: E402

METRICS = ["idf1", "idp", "idr", "mota", "motp", "num_switches", "num_fragmentations",
           "mostly_tracked", "mostly_lost", "num_false_positives", "num_misses"]


def evaluate_tracks(gt: pd.DataFrame, pred: pd.DataFrame, iou_thr: float = 0.5) -> dict:
    """``gt`` / ``pred``: DataFrames with frame,id,x,y,w,h. Returns a flat dict of metrics."""
    acc = mm.MOTAccumulator(auto_id=False)
    gt_g = {f: g for f, g in gt.groupby("frame")}
    pr_g = {f: p for f, p in pred.groupby("frame")}
    for f in sorted(set(gt_g) | set(pr_g)):
        g = gt_g.get(f, gt.iloc[0:0])
        p = pr_g.get(f, pred.iloc[0:0])
        d = mm.distances.iou_matrix(g[["x", "y", "w", "h"]].to_numpy(float),
                                    p[["x", "y", "w", "h"]].to_numpy(float), max_iou=1 - iou_thr)
        acc.update(g["id"].tolist(), p["id"].tolist(), d, frameid=int(f))
    summary = mm.metrics.create().compute(acc, metrics=METRICS, name="x")
    r = summary.iloc[0].to_dict()
    return {
        "IDF1": round(r["idf1"], 3), "IDP": round(r["idp"], 3), "IDR": round(r["idr"], 3),
        "MOTA": round(r["mota"], 3), "MOTP": round(r["motp"], 3),
        "ID_sw": int(r["num_switches"]), "Frag": int(r["num_fragmentations"]),
        "MT": int(r["mostly_tracked"]), "ML": int(r["mostly_lost"]),
        "FP": int(r["num_false_positives"]), "FN": int(r["num_misses"]),
    }
