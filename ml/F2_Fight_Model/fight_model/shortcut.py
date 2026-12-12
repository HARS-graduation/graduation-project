"""Checks that the input pipeline does not leak the label through image quality (F2.2).

Idea: if a feature that has nothing to do with fighting (resolution, sharpness, brightness)
can separate fight from non-fight clips, a network can learn that feature instead of the
fight. We measure each feature's ROC-AUC against the label:
0.5 = no information, 1.0 (or 0.0) = the feature alone gives the label.
"""
from __future__ import annotations

from typing import Dict

import cv2
import numpy as np


def roc_auc(scores, labels) -> float:
    """ROC-AUC with average ranks for ties (Mann-Whitney U). Labels are 0/1."""
    s = np.asarray(scores, float)
    y = np.asarray(labels, int)
    pos, neg = int((y == 1).sum()), int((y == 0).sum())
    if pos == 0 or neg == 0:
        return float("nan")
    order = np.argsort(s, kind="mergesort")
    ranks = np.empty(len(s), float)
    sorted_s = s[order]
    i = 0
    while i < len(s):
        j = i
        while j + 1 < len(s) and sorted_s[j + 1] == sorted_s[i]:
            j += 1
        ranks[order[i:j + 1]] = (i + j) / 2 + 1
        i = j + 1
    return float((ranks[y == 1].sum() - pos * (pos + 1) / 2) / (pos * neg))


def separability(auc: float) -> float:
    """Distance from chance, direction ignored: 0 = useless feature, 0.5 = perfect shortcut."""
    return abs(auc - 0.5)


def frame_features(frame: np.ndarray) -> Dict[str, float]:
    """Quality features of one RGB uint8 frame (as the model would see it)."""
    from .borders import dark_border_fraction
    gray = cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY)
    return {
        "black_border": dark_border_fraction(frame),
        "height": float(frame.shape[0]),
        "width": float(frame.shape[1]),
        "sharpness": float(cv2.Laplacian(gray, cv2.CV_64F).var()),
        "brightness": float(gray.mean()),
        "contrast": float(gray.std()),
    }
