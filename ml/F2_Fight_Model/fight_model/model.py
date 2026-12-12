"""Fight classifier: pretrained video backbone + one-logit head (Tasks F2.1, F2.3).

Backbones come from torchvision (Kinetics-400 weights, downloaded by torchvision on first
use), so nothing beyond torch / torchvision has to be installed on Colab. Each backbone
has a matching input preset in config.py (frames, crop size, mean / std).

Output: one logit per clip; ``fight_score`` = sigmoid(logit) in 0..1 (F1.4 format
``clip_id,score``). With several views per clip (eval crops / temporal views) the scores
of the views are averaged.
"""
from __future__ import annotations

from typing import Dict, Iterable, List, Tuple

import torch
from torch import nn

# name -> (torchvision builder, weights enum, preset name in config.PRESETS)
BACKBONES: Dict[str, Tuple[str, str, str]] = {
    "r2plus1d_18": ("r2plus1d_18", "R2Plus1D_18_Weights", "r2plus1d_18"),
    "r3d_18": ("r3d_18", "R3D_18_Weights", "r2plus1d_18"),        # same input as r2plus1d_18
    "mc3_18": ("mc3_18", "MC3_18_Weights", "r2plus1d_18"),
    "mvit_v2_s": ("mvit_v2_s", "MViT_V2_S_Weights", "mvit_v2_s"),
}


def preset_for(backbone: str) -> str:
    return BACKBONES[backbone][2]


class FightClassifier(nn.Module):
    def __init__(self, backbone: str = "r2plus1d_18", pretrained: bool = True,
                 dropout: float = 0.5):
        super().__init__()
        if backbone not in BACKBONES:
            raise KeyError(f"unknown backbone {backbone!r}; choose from {', '.join(BACKBONES)}")
        import torchvision.models.video as tvv
        builder, weights_name, _ = BACKBONES[backbone]
        weights = getattr(tvv, weights_name).KINETICS400_V1 if pretrained else None
        self.backbone_name = backbone
        self.net = getattr(tvv, builder)(weights=weights)
        if hasattr(self.net, "fc"):                      # ResNet-3D family
            in_f = self.net.fc.in_features
            self.net.fc = nn.Sequential(nn.Dropout(dropout), nn.Linear(in_f, 1))
            self._head = self.net.fc
        else:                                             # MViT: head = Sequential(Dropout, Linear)
            in_f = self.net.head[-1].in_features
            self.net.head = nn.Sequential(nn.Dropout(dropout), nn.Linear(in_f, 1))
            self._head = self.net.head

    # ------------------------------------------------------------------ forward
    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """``x``: [B, C, T, H, W] -> logits [B]; or [B, V, C, T, H, W] -> logits [B, V]."""
        if x.ndim == 6:
            b, v = x.shape[:2]
            return self.net(x.flatten(0, 1)).view(b, v)
        if x.ndim != 5:
            raise ValueError(f"expected a 5-D or 6-D input, got shape {tuple(x.shape)}")
        return self.net(x).squeeze(1)

    @torch.no_grad()
    def fight_score(self, x: torch.Tensor) -> torch.Tensor:
        """Probability of a fight per clip, views averaged: [B]."""
        p = torch.sigmoid(self.forward(x).float())
        return p.mean(1) if p.ndim == 2 else p

    # ------------------------------------------------------------------ training helpers
    def head_parameters(self) -> Iterable[nn.Parameter]:
        return self._head.parameters()

    def backbone_parameters(self) -> List[nn.Parameter]:
        head = {id(p) for p in self._head.parameters()}
        return [p for p in self.parameters() if id(p) not in head]

    def freeze_backbone(self, frozen: bool = True) -> None:
        for p in self.backbone_parameters():
            p.requires_grad = not frozen

    def n_params(self) -> Dict[str, int]:
        return {"total": sum(p.numel() for p in self.parameters()),
                "trainable": sum(p.numel() for p in self.parameters() if p.requires_grad)}


def load_checkpoint(path: str, map_location="cpu") -> Tuple[FightClassifier, dict]:
    """Model + saved info (config, threshold, metrics) from a checkpoint written by train.py."""
    ck = torch.load(path, map_location=map_location, weights_only=False)
    model = FightClassifier(ck["backbone"], pretrained=False, dropout=ck.get("dropout", 0.5))
    model.load_state_dict(ck["state_dict"])
    model.eval()
    return model, ck
