"""Clip input settings for the fight model (Task F2.2).

Everything that depends on the model chosen in F1.5 (number of frames, crop size,
normalization) lives here, so changing the model means picking another preset,
not changing the code.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from typing import Tuple


@dataclass(frozen=True)
class ClipInputConfig:
    # --- temporal sampling -------------------------------------------------
    num_frames: int = 16
    """Frames given to the model per clip."""
    sampling: str = "uniform"
    """``uniform``: ``num_frames`` spread over the whole clip (covers the full 5 s window, F1.1).
    ``stride``: ``num_frames`` consecutive frames taken every ``frame_stride`` frames
    (what X3D / SlowFast were pretrained with; covers ``num_frames * frame_stride`` frames)."""
    frame_stride: int = 5
    eval_views: int = 1
    """Number of temporal views at evaluation for ``stride`` sampling (scores averaged in F2.3)."""
    eval_crops: int = 1
    """Spatial crops at evaluation: 1 = centre, 3 = start / centre / end along the long side.
    With 16:9 video a single centre crop drops about half of the width, so a fight at the edge of
    the frame can be cut out; 3 crops see the whole frame (scores averaged in F2.3)."""
    max_clip_seconds: float = 12.0
    """Clips longer than this are refused by the clip loader (use ``iter_windows`` for long videos)."""

    # --- resolution (resolution-shortcut fix, see README section 3) ---------
    quality_short_side: int = 240
    """Every frame is first resized so its short side is exactly this value, whatever the
    source resolution. RWF-2000 fight clips are mostly 720p and non-fight clips mostly 240p;
    passing everything through the same bottleneck removes resolution as a label cue."""
    model_short_side: int = 256
    crop_size: int = 224
    crop_black_borders: bool = True
    """Cut static black bars (letterbox / pillarbox) before anything else. F1.5 features:
    bars alone separate fight / non-fight on RWF-2000 val (AUC 0.30). See borders.py."""
    spatial: str = "crop"
    """``crop``: resize short side to ``model_short_side`` then crop a square.
    Letterbox padding is not offered on purpose: pad bars would reveal the aspect ratio."""

    # --- normalization -------------------------------------------------------
    mean: Tuple[float, float, float] = (0.45, 0.45, 0.45)
    std: Tuple[float, float, float] = (0.225, 0.225, 0.225)
    layout: str = "CTHW"
    """Output axis order: ``CTHW`` (PyTorchVideo / torchvision video models) or ``TCHW`` (VideoMAE)."""

    # --- training augmentation ----------------------------------------------
    hflip_prob: float = 0.5
    degrade_prob: float = 0.5
    """Probability of the quality degradation (random down-up scale + JPEG) for a training clip.
    Applied to both classes, so sharpness stops being a reliable fight cue."""
    degrade_min_short_side: int = 112
    jpeg_quality: Tuple[int, int] = (35, 90)
    photometric_standardize: bool = True
    """Bring every clip to the same mean grey level and contrast (train AND eval), before
    any jitter. Jitter alone only blurs a brightness gap between the classes; this removes
    it. The gain is limited (``standardize_gain``) so dark, noisy night clips are not
    stretched into pure noise."""
    standardize_mean: float = 115.0   # ~0.45 x 255, the Kinetics mean the presets use
    standardize_std: float = 57.0     # ~0.225 x 255
    standardize_gain: Tuple[float, float] = (0.5, 2.5)
    color_jitter_prob: float = 0.8
    """Probability of a random brightness / contrast / gamma change for a training clip
    (one setting for the whole clip). F1.5 features: mean brightness alone gives AUC 0.69
    on RWF-2000 val, so brightness must stop being a cue."""
    brightness_shift: int = 25
    """Added to every pixel: uniform in [-brightness_shift, +brightness_shift] (0..255 scale)."""
    contrast_range: Tuple[float, float] = (0.75, 1.25)
    gamma_range: Tuple[float, float] = (0.7, 1.4)

    def __post_init__(self) -> None:
        if self.sampling not in ("uniform", "stride"):
            raise ValueError(f"sampling must be 'uniform' or 'stride', got {self.sampling!r}")
        if self.spatial != "crop":
            raise ValueError(f"spatial must be 'crop', got {self.spatial!r}")
        if self.layout not in ("CTHW", "TCHW"):
            raise ValueError(f"layout must be 'CTHW' or 'TCHW', got {self.layout!r}")
        if self.num_frames < 1 or self.frame_stride < 1 or self.eval_views < 1:
            raise ValueError("num_frames, frame_stride and eval_views must be >= 1")
        if self.eval_crops not in (1, 3):
            raise ValueError("eval_crops must be 1 or 3")
        if self.crop_size > self.model_short_side:
            raise ValueError("crop_size cannot be larger than model_short_side")
        if not 0 < self.degrade_min_short_side <= self.quality_short_side:
            raise ValueError("degrade_min_short_side must be in (0, quality_short_side]")
        lo, hi = self.jpeg_quality
        if not 1 <= lo <= hi <= 100:
            raise ValueError("jpeg_quality must be (low, high) within 1..100")
        if not 0 <= self.color_jitter_prob <= 1 or self.brightness_shift < 0:
            raise ValueError("color_jitter_prob must be in [0, 1] and brightness_shift >= 0")
        for name in ("contrast_range", "gamma_range"):
            a, b = getattr(self, name)
            if not 0 < a <= b:
                raise ValueError(f"{name} must be (low, high) with 0 < low <= high")

    def with_overrides(self, **kw) -> "ClipInputConfig":
        return replace(self, **kw)

    def to_dict(self) -> dict:
        return asdict(self)


# Presets: values published with each pretrained model. F1.5 picks one; F2.1 confirms it.
PRESETS = {
    # PyTorchVideo X3D-S (Kinetics-400): 13 frames, sampling rate 6, side 182, crop 160
    "x3d_s": ClipInputConfig(num_frames=13, sampling="stride", frame_stride=6,
                             model_short_side=182, crop_size=160),
    # PyTorchVideo X3D-M (Kinetics-400): 16 frames, sampling rate 5, side 256, crop 224
    "x3d_m": ClipInputConfig(num_frames=16, sampling="stride", frame_stride=5,
                             model_short_side=256, crop_size=224),
    # torchvision r2plus1d_18 / r3d_18 (Kinetics-400): 16 frames, resize 128x171, crop 112
    "r2plus1d_18": ClipInputConfig(num_frames=16, sampling="uniform",
                                   model_short_side=128, crop_size=112,
                                   mean=(0.43216, 0.394666, 0.37645),
                                   std=(0.22803, 0.22145, 0.216989)),
    # torchvision mvit_v2_s (Kinetics-400): 16 frames, resize 256, crop 224, mean 0.45 / std 0.225
    "mvit_v2_s": ClipInputConfig(num_frames=16, sampling="uniform",
                                 model_short_side=256, crop_size=224),
    # VideoMAE base (HuggingFace, Kinetics-400): 16 frames, 224, ImageNet stats, (T, C, H, W)
    "videomae_base": ClipInputConfig(num_frames=16, sampling="uniform",
                                     model_short_side=224, crop_size=224,
                                     mean=(0.485, 0.456, 0.406), std=(0.229, 0.224, 0.225),
                                     layout="TCHW"),
}


def get_config(name: str = "default", **overrides) -> ClipInputConfig:
    if name == "default":
        cfg = ClipInputConfig()
    elif name in PRESETS:
        cfg = PRESETS[name]
    else:
        raise KeyError(f"unknown preset {name!r}; choose from default, {', '.join(PRESETS)}")
    return cfg.with_overrides(**overrides) if overrides else cfg
