"""F2.1 / F2.3 / F2.4: model, metrics, training and prediction scripts (CPU, random weights)."""
import csv
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

torch = pytest.importorskip("torch")
pytest.importorskip("torchvision")

from fight_model.metrics import (at_threshold, auc_by_group, height_bin, summary,  # noqa: E402
                                 threshold_for_recall)
from fight_model.model import FightClassifier, load_checkpoint, preset_for  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def test_model_shapes_scores_and_freezing():
    m = FightClassifier("r2plus1d_18", pretrained=False).eval()
    assert m(torch.randn(2, 3, 4, 112, 112)).shape == (2,)
    assert m(torch.randn(2, 3, 3, 4, 112, 112)).shape == (2, 3)          # 3 views
    s = m.fight_score(torch.randn(2, 3, 3, 4, 112, 112))
    assert s.shape == (2,) and bool(((s >= 0) & (s <= 1)).all())
    m.freeze_backbone(True)
    assert m.n_params()["trainable"] == 513                               # head only: 512 + 1
    m.freeze_backbone(False)
    assert m.n_params()["trainable"] == m.n_params()["total"]
    with pytest.raises(ValueError):
        m(torch.randn(3, 4, 112, 112))
    with pytest.raises(KeyError):
        FightClassifier("i3d", pretrained=False)
    assert preset_for("r3d_18") == "r2plus1d_18" and preset_for("mvit_v2_s") == "mvit_v2_s"


def test_threshold_rule_matches_f14():
    """F1.4: thresholds 0.05..0.95, lowest FPR with recall >= 0.8, ties -> higher threshold."""
    y = [1, 1, 1, 1, 1, 0, 0, 0, 0, 0]
    s = [0.9, 0.8, 0.7, 0.6, 0.2, 0.55, 0.3, 0.1, 0.05, 0.4]
    best = threshold_for_recall(s, y)
    assert best["recall"] >= 0.8 and best["fpr"] == 0.0 and best["threshold"] == 0.6
    m = at_threshold(s, y, 0.5)
    assert (m["tp"], m["fp"], m["fn"], m["tn"]) == (4, 1, 1, 4)
    g = auc_by_group(s, y, ["a"] * 5 + ["b"] * 5)
    assert set(g) == {"a", "b"}
    assert [height_bin(h) for h in (240, 360, 720, "")] == ["<=240", "241-480", ">480", "unknown"]
    assert 0 < summary(s, y)["log_loss"] < 5


def _tiny_set(tmp_path, n_train=8, n_val=6):
    import cv2
    rows = []
    for split, n in (("train", n_train), ("val", n_val)):
        for k in range(n):
            lab = "fight" if k % 2 == 0 else "non_fight"
            rng = np.random.default_rng(k + (100 if split == "val" else 0))
            p = tmp_path / f"{split}_{k}.avi"
            vw = cv2.VideoWriter(str(p), cv2.VideoWriter_fourcc(*"MJPG"), 30, (160, 120))
            for i in range(20):
                f = np.full((120, 160, 3), 90, np.uint8)
                x = int(rng.integers(20, 140)) if lab == "fight" else 20 + 5 * i
                cv2.rectangle(f, (x - 8, 40), (x + 8, 80), (0, 0, 255), -1)
                vw.write(f)
            vw.release()
            rows.append(dict(clip_id=f"{split}:{k}", label=lab, clip_path=str(p), split=split,
                             orig_height=120 if k % 3 else 720, cache_codec="x"))
    csv_path = tmp_path / "clips.csv"
    with open(csv_path, "w", newline="") as fh:
        w = csv.DictWriter(fh, list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    return csv_path


def test_train_resume_predict_end_to_end(tmp_path):
    csv_path = _tiny_set(tmp_path)
    out = tmp_path / "run"
    base = [sys.executable, str(ROOT / "scripts" / "train.py"), "--csv", str(csv_path), "--out-dir", str(out),
            "--no-pretrained", "--freeze-epochs", "1", "--batch-size", "4", "--num-frames", "4",
            "--workers", "0", "--final-eval-crops", "1"]
    res = subprocess.run(base + ["--epochs", "2"], capture_output=True, text=True)
    assert res.returncode == 0, res.stdout[-2000:] + res.stderr[-2000:]
    for f in ("best.pt", "last.pt", "history.csv", "val_preds.csv", "val_labels.csv", "report.json", "report.md"):
        assert (out / f).is_file(), f
    rep = json.loads((out / "report.json").read_text())
    assert 0.05 <= rep["threshold"] <= 0.95 and "auc_by_source_height" in rep["val"]
    hist = list(csv.DictReader(open(out / "history.csv")))
    assert len(hist) == 2 and hist[0]["frozen_backbone"] == "True" and hist[1]["frozen_backbone"] == "False"
    preds = list(csv.DictReader(open(out / "val_preds.csv")))
    assert len(preds) == 6 and all(0 <= float(p["score"]) <= 1 for p in preds)
    # resume continues from epoch 2
    res = subprocess.run(base + ["--epochs", "3", "--resume"], capture_output=True, text=True)
    assert res.returncode == 0 and "resumed after epoch 1" in res.stdout
    assert len(list(csv.DictReader(open(out / "history.csv")))) == 3
    # checkpoint carries model, input config and threshold
    model, ck = load_checkpoint(str(out / "best.pt"))
    assert ck["backbone"] == "r2plus1d_18" and "threshold" in ck and ck["config"]["num_frames"] == 4
    # predict: clips mode and video mode
    pc = tmp_path / "p.csv"
    res = subprocess.run([sys.executable, str(ROOT / "scripts" / "predict.py"), "--checkpoint", str(out / "best.pt"),
                          "--csv", str(csv_path), "--split", "val", "--out", str(pc)], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr[-2000:]
    assert len(list(csv.DictReader(open(pc)))) == 6
    ev = tmp_path / "ev.csv"
    res = subprocess.run([sys.executable, str(ROOT / "scripts" / "predict.py"), "--checkpoint", str(out / "best.pt"),
                          "--video", str(tmp_path / "val_0.avi"), "--window", "0.4", "--stride", "0.2",
                          "--out", str(ev)], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr[-2000:]
    rows = list(csv.DictReader(open(ev)))
    assert rows and set(rows[0]) == {"video", "start_sec", "end_sec", "score"}


def test_setup_check_script(tmp_path):
    csv_path = _tiny_set(tmp_path, 2, 2)
    res = subprocess.run([sys.executable, str(ROOT / "scripts" / "setup_check.py"), "--csv", str(csv_path),
                          "--no-pretrained", "--n", "2", "--out", str(tmp_path / "o")], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr[-2000:]
    info = json.loads((tmp_path / "o" / "setup_check.json").read_text())
    assert info["forward"]["scores_in_0_1"] and not info["forward"]["nan"]
    assert info["speed_ms_per_clip"]["batch_1"] > 0
