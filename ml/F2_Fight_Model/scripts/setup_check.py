"""F2.1 model setup check: pretrained weights, input preset, one forward pass, speed.

Loads the Kinetics-400 weights (torchvision downloads them on the first run), checks that
the F2.2 input preset matches what the weights expect, runs real cached clips through the
model and measures the time per clip on the current device (batch 1 = live camera,
batch 8 = offline). Writes <out>/setup_check.json and setup_check.md.

Example (Colab, GPU):
  python scripts/setup_check.py --csv /content/drive/MyDrive/HARS/fight_cache_240/clips_cached.csv \
      --backbone r2plus1d_18 --out results/f2_1
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import torch  # noqa: E402

from fight_model.config import get_config  # noqa: E402
from fight_model.data import FightClipDataset, load_clips  # noqa: E402
from fight_model.model import BACKBONES, FightClassifier, preset_for  # noqa: E402


def timed(model, x, device, amp, reps=10):
    with torch.no_grad():
        for _ in range(2):  # warm-up
            with torch.autocast(device_type=device.type, dtype=torch.float16, enabled=amp):
                model(x)
        if device.type == "cuda":
            torch.cuda.synchronize()
        t = time.time()
        for _ in range(reps):
            with torch.autocast(device_type=device.type, dtype=torch.float16, enabled=amp):
                model(x)
        if device.type == "cuda":
            torch.cuda.synchronize()
    return (time.time() - t) / reps


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv", required=True, help="clips_cached.csv (or any F1.3-style split CSV)")
    ap.add_argument("--backbone", default="r2plus1d_18", choices=list(BACKBONES))
    ap.add_argument("--split", default="val")
    ap.add_argument("--n", type=int, default=8, help="clips to run")
    ap.add_argument("--no-pretrained", action="store_true")
    ap.add_argument("--device", default="auto")
    ap.add_argument("--out", default="results/f2_1")
    a = ap.parse_args()

    device = torch.device("cuda" if (a.device == "auto" and torch.cuda.is_available())
                          else ("cpu" if a.device == "auto" else a.device))
    amp = device.type == "cuda"
    preset = preset_for(a.backbone)
    cfg = get_config(preset)
    info = {"backbone": a.backbone, "preset": preset, "device": str(device),
            "gpu": torch.cuda.get_device_name(0) if amp else None,
            "torch": torch.__version__}

    # 1) weights and what they expect
    if not a.no_pretrained:
        import torchvision.models.video as tvv
        w = getattr(tvv, BACKBONES[a.backbone][1]).KINETICS400_V1
        t = w.transforms()
        expect = {"crop": list(getattr(t, "crop_size", [])), "resize": list(getattr(t, "resize_size", [])),
                  "mean": [round(v, 4) for v in getattr(t, "mean", [])],
                  "std": [round(v, 4) for v in getattr(t, "std", [])]}
        acc = w.meta.get("_metrics", {}).get("Kinetics-400", {})
        info["weights"] = {"name": str(w), "kinetics400_acc": acc, "expects": expect}
        ok_crop = not expect["crop"] or expect["crop"][0] == cfg.crop_size
        ok_norm = (not expect["mean"] or np.allclose(expect["mean"], cfg.mean, atol=1e-3)) and \
                  (not expect["std"] or np.allclose(expect["std"], cfg.std, atol=1e-3))
        info["preset_matches_weights"] = {"crop": bool(ok_crop), "mean_std": bool(ok_norm)}
        print("weights:", w, "| Kinetics-400:", acc)
        print("weights expect:", expect)
        print(f"F2.2 preset {preset}: crop {cfg.crop_size}, mean {cfg.mean}, std {cfg.std} -> "
              f"crop {'OK' if ok_crop else 'DIFFERENT'}, mean/std {'OK' if ok_norm else 'DIFFERENT'}")

    model = FightClassifier(a.backbone, pretrained=not a.no_pretrained).to(device).eval()
    info["params"] = model.n_params()

    # 2) real clips through the model
    recs = load_clips(a.csv, [a.split])[: a.n]
    ds = FightClipDataset(recs, cfg, train=False)
    t = time.time()
    xs = [torch.from_numpy(ds[i]["video"]) for i in range(len(ds))]
    load_s = (time.time() - t) / max(1, len(ds))
    x = torch.stack(xs).to(device)
    scores = model.fight_score(x).cpu().numpy()
    info["forward"] = {"input_shape": list(x.shape), "scores": [round(float(s), 4) for s in scores],
                       "scores_in_0_1": bool(np.all((scores >= 0) & (scores <= 1))),
                       "nan": bool(np.isnan(scores).any())}
    info["load_seconds_per_clip"] = round(load_s, 3)
    print("input", tuple(x.shape), "-> scores", np.round(scores, 3), "(untrained head: ~0.5 expected)")

    # 3) speed
    s1 = timed(model, x[:1], device, amp)
    s8 = timed(model, x[: min(8, len(x))], device, amp) / min(8, len(x))
    info["speed_ms_per_clip"] = {"batch_1": round(1000 * s1, 1), "batch_8": round(1000 * s8, 1)}
    print(f"model time per 5 s clip: {1000 * s1:.1f} ms (batch 1), {1000 * s8:.1f} ms (batch 8); "
          f"loading {1000 * load_s:.0f} ms per clip")
    cams = int(1.0 // s1) if s1 > 0 else 0
    info["cameras_at_1_window_per_s"] = cams
    print(f"-> one window per second per camera: about {cams} cameras for the fight model alone "
          f"(detector + tracker not included)")

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "setup_check.json").write_text(json.dumps(info, indent=2))
    md = [f"# F2.1 setup check: {a.backbone}", "",
          f"- device: {info['device']} {info['gpu'] or ''}, torch {info['torch']}",
          f"- parameters: {info['params']['total']:,}"]
    if "weights" in info:
        md += [f"- weights: `{info['weights']['name']}`, Kinetics-400 {info['weights']['kinetics400_acc']}",
               f"- preset `{preset}` matches the weights: {info['preset_matches_weights']}"]
    md += [f"- input {info['forward']['input_shape']}, scores in 0..1: {info['forward']['scores_in_0_1']}, "
           f"NaN: {info['forward']['nan']}",
           f"- model time per clip: {info['speed_ms_per_clip']['batch_1']} ms (batch 1), "
           f"{info['speed_ms_per_clip']['batch_8']} ms (batch 8)",
           f"- loading (cached clip): {1000 * load_s:.0f} ms per clip",
           f"- fight model alone at one 5 s window per second: about {cams} camera(s)"]
    (out / "setup_check.md").write_text("\n".join(md) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
