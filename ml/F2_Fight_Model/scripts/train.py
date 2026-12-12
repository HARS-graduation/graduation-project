"""Fine-tune the fight classifier and pick the threshold (Tasks F2.3 + F2.4).

Reads the cached split CSV from F2.2 (clips_cached.csv), trains on `train`, selects the
best epoch by validation ROC-AUC, then writes everything F1.4 / F1.6 / F3.x need.

Example (Colab, T4):
  python scripts/train.py --csv /content/drive/MyDrive/HARS/fight_cache_240/clips_cached.csv \
      --out-dir /content/drive/MyDrive/HARS/f2_runs/r2plus1d_18 --epochs 15

Schedule: the first --freeze-epochs epochs train only the new head (the pretrained
features are not disturbed by a random head), then everything is fine-tuned with
AdamW + cosine decay. Mixed precision on GPU. Early stop after --patience epochs
without a better validation AUC. Checkpoints go to --out-dir after every epoch, so a
Colab disconnect loses at most one epoch: run the same command with --resume.

Output in --out-dir:
  best.pt              model + config + threshold (load with fight_model.model.load_checkpoint)
  last.pt              for --resume
  history.csv          loss / val AUC per epoch
  val_preds.csv        clip_id,score  (F1.4 clip mode input; final eval with --final-eval-crops)
  val_labels.csv       the matching labels (F1.4 input)
  report.json / .md    AUC, metrics at 0.5 and at the recall >= 0.80 threshold, AUC by source resolution
  f14/                 F1.4 evaluate_fight.py output, if --f14-script is given
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import torch  # noqa: E402
from torch.utils.data import DataLoader  # noqa: E402

from fight_model.config import get_config  # noqa: E402
from fight_model.data import FightClipDataset, load_clips  # noqa: E402
from fight_model.metrics import auc_by_group, height_bin, summary  # noqa: E402
from fight_model.model import BACKBONES, FightClassifier, preset_for  # noqa: E402


def parse() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv", required=True, help="clips_cached.csv from scripts/build_cache.py")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--train-split", default="train")
    ap.add_argument("--val-split", default="val")
    ap.add_argument("--backbone", default="r2plus1d_18", choices=list(BACKBONES))
    ap.add_argument("--preset", default=None, help="input preset (default: the backbone's)")
    ap.add_argument("--num-frames", type=int, default=None)
    ap.add_argument("--sampling", choices=["uniform", "stride"], default=None)
    ap.add_argument("--frame-stride", type=int, default=None)
    ap.add_argument("--quality-short-side", type=int, default=240)
    ap.add_argument("--no-pretrained", action="store_true", help="random init (tests only)")
    ap.add_argument("--epochs", type=int, default=15)
    ap.add_argument("--freeze-epochs", type=int, default=1)
    ap.add_argument("--batch-size", type=int, default=16)
    ap.add_argument("--lr", type=float, default=1e-4, help="backbone learning rate")
    ap.add_argument("--head-lr", type=float, default=1e-3)
    ap.add_argument("--weight-decay", type=float, default=1e-4)
    ap.add_argument("--dropout", type=float, default=0.5)
    ap.add_argument("--patience", type=int, default=4)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--device", default="auto")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--final-eval-crops", type=int, choices=[1, 3], default=3,
                    help="spatial crops for the final validation predictions (3 = whole width)")
    ap.add_argument("--f14-script", default=None, help="path to F1.4 evaluate_fight.py (optional)")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--limit", type=int, default=0, help="use only N clips per split (quick test)")
    return ap.parse_args()


def make_cfg(a, **extra):
    over = {"quality_short_side": a.quality_short_side,
            "degrade_min_short_side": min(112, a.quality_short_side)}
    for k in ("num_frames", "sampling", "frame_stride"):
        if getattr(a, k) is not None:
            over[k] = getattr(a, k)
    over.update(extra)
    return get_config(a.preset or preset_for(a.backbone), **over)


def predict(model, ds, device, batch_size, workers, amp) -> np.ndarray:
    dl = DataLoader(ds, batch_size=batch_size, shuffle=False, num_workers=workers)
    model.eval()
    out = []
    with torch.no_grad():
        for b in dl:
            x = b["video"].to(device, non_blocking=True)
            with torch.autocast(device_type=device.type, dtype=torch.float16, enabled=amp):
                out.append(model.fight_score(x).float().cpu())
    return torch.cat(out).numpy()


def write_preds(path, records, scores):
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["clip_id", "score"])
        for r, s in zip(records, scores):
            w.writerow([r.clip_id, f"{float(s):.6f}"])


def write_labels(path, records):
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["clip_id", "label", "negative_subtype", "group_id"])
        for r in records:
            w.writerow([r.clip_id, "fight" if r.label == 1 else "non_fight", r.negative_subtype, r.group_id])


def main() -> int:
    a = parse()
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    torch.manual_seed(a.seed)
    np.random.seed(a.seed)
    device = torch.device("cuda" if (a.device == "auto" and torch.cuda.is_available())
                          else ("cpu" if a.device == "auto" else a.device))
    amp = device.type == "cuda"
    print(f"device {device}{' (' + torch.cuda.get_device_name(0) + ')' if amp else ''}, AMP {amp}")

    train_rec = load_clips(a.csv, [a.train_split])
    val_rec = load_clips(a.csv, [a.val_split])
    if a.limit:
        train_rec = train_rec[: a.limit]
        val_rec = val_rec[: a.limit]
    if not train_rec or not val_rec:
        sys.exit(f"empty split: train {len(train_rec)}, val {len(val_rec)}")
    cfg = make_cfg(a)
    val_cfg = cfg.with_overrides(eval_crops=1)
    ds_tr = FightClipDataset(train_rec, cfg, train=True, seed=a.seed)
    ds_va = FightClipDataset(val_rec, val_cfg, train=False)
    print(f"train {len(ds_tr)} {ds_tr.class_counts()} | val {len(ds_va)} {ds_va.class_counts()}")
    print(f"input: {a.preset or preset_for(a.backbone)} {cfg.num_frames} frames {cfg.sampling}, "
          f"crop {cfg.crop_size}, quality side {cfg.quality_short_side}")

    model = FightClassifier(a.backbone, pretrained=not a.no_pretrained, dropout=a.dropout).to(device)
    opt = torch.optim.AdamW([{"params": model.backbone_parameters(), "lr": a.lr},
                             {"params": list(model.head_parameters()), "lr": a.head_lr}],
                            weight_decay=a.weight_decay)
    base_lrs = [a.lr, a.head_lr]
    scaler = torch.amp.GradScaler("cuda", enabled=amp)
    loss_fn = torch.nn.BCEWithLogitsLoss()
    g = torch.Generator()
    g.manual_seed(a.seed)
    dl_tr = DataLoader(ds_tr, batch_size=a.batch_size, shuffle=True, num_workers=a.workers,
                       drop_last=len(ds_tr) > a.batch_size, generator=g,
                       pin_memory=amp, persistent_workers=False)

    start_epoch, best_auc, best_loss, best_epoch, history = 0, -1.0, float("inf"), -1, []
    if a.resume and (out / "last.pt").is_file():
        ck = torch.load(out / "last.pt", map_location=device, weights_only=False)
        model.load_state_dict(ck["state_dict"])
        opt.load_state_dict(ck["optimizer"])
        scaler.load_state_dict(ck["scaler"])
        start_epoch, best_auc, best_epoch = ck["epoch"] + 1, ck["best_auc"], ck["best_epoch"]
        best_loss = ck.get("best_loss", float("inf"))
        history = ck["history"]
        print(f"resumed after epoch {ck['epoch']} (best val AUC {best_auc:.3f} at epoch {best_epoch})")

    def save_best(epoch, metrics):
        torch.save({"state_dict": model.state_dict(), "backbone": a.backbone, "dropout": a.dropout,
                    "config": cfg.to_dict(), "epoch": epoch, "val_metrics": metrics,
                    "args": vars(a)}, out / "best.pt")

    train_epochs = a.epochs - a.freeze_epochs
    for epoch in range(start_epoch, a.epochs):
        t0 = time.time()
        frozen = epoch < a.freeze_epochs
        model.freeze_backbone(frozen)
        # cosine decay over the fine-tuning epochs; head-only epochs use the full head lr
        f = 1.0 if frozen else 0.5 * (1 + math.cos(math.pi * (epoch - a.freeze_epochs) / max(1, train_epochs)))
        for grp, lr in zip(opt.param_groups, base_lrs):
            grp["lr"] = lr * f
        ds_tr.set_epoch(epoch)
        model.train()
        losses = []
        for b in dl_tr:
            x = b["video"].to(device, non_blocking=True)
            y = b["label"].float().to(device, non_blocking=True)
            opt.zero_grad(set_to_none=True)
            with torch.autocast(device_type=device.type, dtype=torch.float16, enabled=amp):
                loss = loss_fn(model(x).float(), y)
            scaler.scale(loss).backward()
            scaler.unscale_(opt)
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            scaler.step(opt)
            scaler.update()
            losses.append(float(loss.detach()))
        t_train = time.time() - t0
        scores = predict(model, ds_va, device, a.batch_size, a.workers, amp)
        yv = ds_va.labels()
        m = summary(scores, yv)
        row = {"epoch": epoch, "frozen_backbone": frozen, "lr_backbone": opt.param_groups[0]["lr"],
               "train_loss": float(np.mean(losses)) if losses else float("nan"),
               "val_auc": m["auc"], "val_loss": m["log_loss"], "val_acc_at_0.5": m["at_0.5"]["accuracy"],
               "seconds": round(time.time() - t0, 1), "train_seconds": round(t_train, 1)}
        history.append(row)
        # best = higher val AUC; on a tie (e.g. AUC saturated) the lower val loss
        improved = m["auc"] > best_auc + 1e-9 or (abs(m["auc"] - best_auc) <= 1e-9 and m["log_loss"] < best_loss)
        if improved:
            best_auc, best_loss, best_epoch = m["auc"], m["log_loss"], epoch
            save_best(epoch, m)
        torch.save({"state_dict": model.state_dict(), "optimizer": opt.state_dict(),
                    "scaler": scaler.state_dict(), "epoch": epoch, "best_auc": best_auc, "best_loss": best_loss,
                    "best_epoch": best_epoch, "history": history}, out / "last.pt")
        with open(out / "history.csv", "w", newline="") as fh:
            w = csv.DictWriter(fh, list(history[0]))
            w.writeheader()
            w.writerows(history)
        print(f"epoch {epoch:2d} {'[head only] ' if frozen else ''}loss {row['train_loss']:.4f}  "
              f"val AUC {m['auc']:.3f}  val loss {m['log_loss']:.3f}  acc@0.5 {row['val_acc_at_0.5']:.3f}  "
              f"{row['seconds']:.0f}s{'  *best*' if improved else ''}", flush=True)
        if epoch - best_epoch >= a.patience:
            print(f"early stop: no better val AUC for {a.patience} epochs")
            break

    # ------------------------------------------------------------ final evaluation with best.pt
    ck = torch.load(out / "best.pt", map_location=device, weights_only=False)
    model.load_state_dict(ck["state_dict"])
    final_ds = FightClipDataset(val_rec, cfg.with_overrides(eval_crops=a.final_eval_crops), train=False)
    scores = predict(model, final_ds, device, max(1, a.batch_size // a.final_eval_crops), a.workers, amp)
    yv = final_ds.labels()
    m = summary(scores, yv)
    groups = [height_bin(r.extra.get("orig_height")) for r in val_rec]
    m["auc_by_source_height"] = auc_by_group(scores, yv, groups)
    thr = m["at_recall_target"]["threshold"] if m["at_recall_target"] else 0.5
    write_preds(out / "val_preds.csv", val_rec, scores)
    write_labels(out / "val_labels.csv", val_rec)
    ck.update(threshold=thr, final_val_metrics=m, final_eval_crops=a.final_eval_crops)
    torch.save(ck, out / "best.pt")
    report = {"backbone": a.backbone, "best_epoch": best_epoch, "epochs_run": len(history),
              "final_eval_crops": a.final_eval_crops, "threshold": thr, "val": m,
              "note": "validation numbers (RWF-2000 val); the threshold is chosen on the same set, "
                      "so its precision / FPR are optimistic until a test set exists"}
    (out / "report.json").write_text(json.dumps(report, indent=2, default=float))
    a5, at = m["at_0.5"], m["at_recall_target"]
    lines = [f"# F2.4 result: {a.backbone}", "",
             f"Best epoch {best_epoch} of {len(history)}; final eval with {a.final_eval_crops} crop(s).", "",
             "| | value |", "|---|---|",
             f"| val ROC-AUC | **{m['auc']:.3f}** |",
             f"| at 0.5: precision / recall / FPR | {a5['precision']:.3f} / {a5['recall']:.3f} / {a5['fpr']:.3f} |"]
    if at:
        lines.append(f"| threshold for recall >= 0.80 | **{at['threshold']:.2f}** |")
        lines.append(f"| at that threshold: precision / recall / FPR | {at['precision']:.3f} / {at['recall']:.3f} / {at['fpr']:.3f} |")
    lines += ["", "AUC inside source-resolution groups (a resolution shortcut would drop to ~0.5 here):", "",
              "| source height | clips | fight | AUC |", "|---|---|---|---|"]
    for k, v in m["auc_by_source_height"].items():
        lines.append(f"| {k} | {v['n']} | {v['n_fight']} | {v['auc']:.3f} |")
    lines += ["", "Validation numbers only: the threshold is chosen on the same clips (no test set yet)."]
    (out / "report.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))

    if a.f14_script:
        f14 = out / "f14"
        res = subprocess.run([sys.executable, a.f14_script, "--mode", "clip", str(out / "val_labels.csv"),
                              str(out / "val_preds.csv"), "--threshold", f"{thr:.2f}", "--out", str(f14)],
                             capture_output=True, text=True)
        print(res.stdout[-3000:])
        if res.returncode != 0:
            print("F1.4 evaluation failed:", res.stderr[-2000:])
    return 0


if __name__ == "__main__":
    sys.exit(main())
