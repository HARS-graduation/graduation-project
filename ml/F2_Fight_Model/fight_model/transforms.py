"""Spatial transforms, augmentation and normalization for clips (Task F2.2).

All functions take and return ``[T, H, W, 3]`` RGB uint8 arrays (except ``normalize``),
and apply the *same* random choice to every frame of a clip so the motion stays intact.
"""
from __future__ import annotations

from typing import Optional, Tuple

import cv2
import numpy as np

from .config import ClipInputConfig
from .video import resize_short_side


def resize_clip_short_side(frames: np.ndarray, short_side: int) -> np.ndarray:
    if min(frames.shape[1:3]) == short_side:
        return frames
    return np.stack([resize_short_side(f, short_side) for f in frames])


def crop_box(h: int, w: int, size: int, train: bool,
             rng: Optional[np.random.Generator]) -> Tuple[int, int]:
    """Top-left corner of a ``size`` x ``size`` crop (random when training, centred otherwise)."""
    if size > h or size > w:
        raise ValueError(f"crop {size} larger than frame {h}x{w}")
    if train:
        return int(rng.integers(0, h - size + 1)), int(rng.integers(0, w - size + 1))
    return (h - size) // 2, (w - size) // 2


def crop_clip(frames: np.ndarray, size: int, train: bool,
              rng: Optional[np.random.Generator] = None) -> np.ndarray:
    y, x = crop_box(frames.shape[1], frames.shape[2], size, train, rng)
    return frames[:, y:y + size, x:x + size]


def three_crops(frames: np.ndarray, size: int) -> list:
    """Start, centre and end crops along the long side (centred on the short side)."""
    h, w = frames.shape[1:3]
    if h <= w:
        y = (h - size) // 2
        return [frames[:, y:y + size, x:x + size] for x in (0, (w - size) // 2, w - size)]
    x = (w - size) // 2
    return [frames[:, y:y + size, x:x + size] for y in (0, (h - size) // 2, h - size)]


def degrade_clip(frames: np.ndarray, rng: np.random.Generator,
                 min_short_side: int, jpeg_quality: Tuple[int, int]) -> np.ndarray:
    """Simulate a worse camera: shrink to a random lower resolution, enlarge back, JPEG.

    Shape and dtype do not change. One random setting per clip.
    """
    h, w = frames.shape[1:3]
    cur = min(h, w)
    target = int(rng.integers(min_short_side, cur + 1))
    q = int(rng.integers(jpeg_quality[0], jpeg_quality[1] + 1))
    out = np.empty_like(frames)
    for i, f in enumerate(frames):
        g = f
        if target < cur:
            g = cv2.resize(resize_short_side(f, target), (w, h), interpolation=cv2.INTER_LINEAR)
        ok, buf = cv2.imencode(".jpg", cv2.cvtColor(g, cv2.COLOR_RGB2BGR),
                               [cv2.IMWRITE_JPEG_QUALITY, q])
        if not ok:  # pragma: no cover - OpenCV always has a JPEG encoder
            out[i] = g
            continue
        out[i] = cv2.cvtColor(cv2.imdecode(buf, cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)
    return out


def standardize_clip(frames: np.ndarray, target_mean: float, target_std: float,
                     gain_range=(0.5, 2.5)) -> np.ndarray:
    """Same mean grey level and contrast for every clip (one affine LUT for the whole clip).

    Measured on the grey values of a few frames; the contrast gain is clipped to
    ``gain_range`` so a dark, flat clip is not stretched without limit.
    """
    sample = frames[::max(1, len(frames) // 4)]
    grey = cv2.cvtColor(np.ascontiguousarray(sample.reshape(-1, sample.shape[2], 3)),
                        cv2.COLOR_RGB2GRAY).astype(np.float32)
    m, sd = float(grey.mean()), float(grey.std())
    gain = float(np.clip(target_std / max(sd, 1e-3), *gain_range))
    v = np.arange(256, dtype=np.float32)
    lut = np.clip((v - m) * gain + target_mean, 0, 255).round().astype(np.uint8)
    return cv2.LUT(frames, lut)


def color_jitter_clip(frames: np.ndarray, rng: np.random.Generator,
                      brightness_shift: int, contrast_range, gamma_range) -> np.ndarray:
    """One random gamma, contrast and brightness for the whole clip, applied with a LUT
    (fast, uint8 in and out). Contrast is around the clip's own mean grey level."""
    gamma = float(np.exp(rng.uniform(np.log(gamma_range[0]), np.log(gamma_range[1]))))
    contrast = float(rng.uniform(*contrast_range))
    shift = float(rng.uniform(-brightness_shift, brightness_shift))
    v = np.arange(256, dtype=np.float32)
    g = 255.0 * (v / 255.0) ** gamma
    m = float(g[frames[::max(1, len(frames) // 4)].reshape(-1)].mean())
    lut = np.clip((g - m) * contrast + m + shift, 0, 255).round().astype(np.uint8)
    return cv2.LUT(frames, lut)


def normalize(frames: np.ndarray, mean, std, layout: str = "CTHW") -> np.ndarray:
    """uint8 [T, H, W, 3] -> float32, scaled to [0, 1], minus mean, divided by std."""
    x = frames.astype(np.float32) / 255.0
    x -= np.asarray(mean, np.float32)
    x /= np.asarray(std, np.float32)
    if layout == "CTHW":
        x = x.transpose(3, 0, 1, 2)
    elif layout == "TCHW":
        x = x.transpose(0, 3, 1, 2)
    else:
        raise ValueError(f"unknown layout {layout!r}")
    return np.ascontiguousarray(x)


def spatial_pipeline(frames: np.ndarray, cfg: ClipInputConfig, train: bool,
                     rng: Optional[np.random.Generator] = None) -> np.ndarray:
    """Quality-resolution frames -> cropped uint8 frames ready for ``normalize``.

    Order (train): standardize -> colour jitter (p) -> degrade (p) -> resize to model side
                   -> random crop -> flip (p).
    Order (eval):  standardize -> resize to model side -> centre crop
                   (or 3 crops -> returns ``[3, T, h, w, 3]`` when ``eval_crops == 3``).
    """
    if train and rng is None:
        rng = np.random.default_rng()
    if min(frames.shape[1:3]) != cfg.quality_short_side:
        # frames that did not come through decode_clip / iter_windows
        frames = resize_clip_short_side(frames, cfg.quality_short_side)
    if cfg.photometric_standardize:
        frames = standardize_clip(frames, cfg.standardize_mean, cfg.standardize_std,
                                  cfg.standardize_gain)
    if train and cfg.color_jitter_prob > 0 and rng.random() < cfg.color_jitter_prob:
        frames = color_jitter_clip(frames, rng, cfg.brightness_shift, cfg.contrast_range,
                                   cfg.gamma_range)
    if train and cfg.degrade_prob > 0 and rng.random() < cfg.degrade_prob:
        frames = degrade_clip(frames, rng, cfg.degrade_min_short_side, cfg.jpeg_quality)
    frames = resize_clip_short_side(frames, cfg.model_short_side)
    if not train and cfg.eval_crops == 3:
        return np.stack([np.ascontiguousarray(c) for c in three_crops(frames, cfg.crop_size)])
    frames = crop_clip(frames, cfg.crop_size, train, rng)
    if train and cfg.hflip_prob > 0 and rng.random() < cfg.hflip_prob:
        frames = frames[:, :, ::-1]
    return np.ascontiguousarray(frames)
