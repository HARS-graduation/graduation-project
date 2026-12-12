import cv2
import numpy as np
import pytest

from fight_model.borders import content_box, dark_border_fraction, detect_black_borders
from fight_model.config import ClipInputConfig, get_config
from fight_model.data import ClipLoader
from fight_model.shortcut import frame_features, roc_auc
from fight_model.transforms import color_jitter_clip, spatial_pipeline
from fight_model.video import decode_clip


def write(path, frames, fps=30):
    h, w = frames[0].shape[:2]
    vw = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), fps, (w, h))
    for f in frames:
        vw.write(f)
    vw.release()
    return str(path)


def scene(h, w, n=30, seed=0, level=(60, 200)):
    rng = np.random.default_rng(seed)
    base = cv2.GaussianBlur(rng.integers(*level, (h, w, 3), dtype=np.uint8), (0, 0), 2)
    out = []
    for i in range(n):
        f = base.copy()
        cv2.circle(f, (int(w * (0.2 + 0.6 * i / n)), h // 2), max(4, h // 10), (255, 255, 255), -1)
        out.append(f)
    return out


def letterbox(frames, top, bottom, left=0, right=0):
    out = []
    for f in frames:
        g = f.copy()
        h, w = g.shape[:2]
        g[:top] = 0
        g[h - bottom:] = 0
        g[:, :left] = 0
        g[:, w - right:] = 0
        out.append(g)
    return out


def test_letterbox_and_pillarbox_are_found(tmp_path):
    lb = write(tmp_path / "lb.avi", letterbox(scene(360, 640), 45, 45))
    x1, y1, x2, y2 = detect_black_borders(lb)
    assert (x1, x2) == (0, 640) and abs(y1 - 45) <= 2 and abs(y2 - 315) <= 2
    pb = write(tmp_path / "pb.avi", letterbox(scene(360, 640), 0, 0, 80, 80))
    x1, y1, x2, y2 = detect_black_borders(pb)
    assert abs(x1 - 80) <= 2 and abs(x2 - 560) <= 2 and (y1, y2) == (0, 360)


def test_no_bars_no_crop(tmp_path):
    assert detect_black_borders(write(tmp_path / "n.avi", scene(240, 320))) is None


def test_dark_night_scene_is_not_cut(tmp_path):
    """Night footage is dark but noisy: it must not be mistaken for black bars."""
    rng = np.random.default_rng(1)
    frames = [np.clip(rng.normal(14, 9, (240, 320, 3)), 0, 255).astype(np.uint8) for _ in range(20)]
    assert detect_black_borders(write(tmp_path / "night.avi", frames)) is None


def test_dark_object_passing_at_the_edge_is_not_cut():
    frames = scene(240, 320, 10)
    frames[3] = frames[3].copy()
    frames[3][:40] = 0          # a dark object at the top in one frame only
    assert content_box(frames) is None


def test_almost_all_black_clip_is_kept_whole():
    frames = letterbox(scene(240, 320, 5), 100, 100)   # only 40 rows of picture left
    assert content_box(frames) is None


def test_decode_cuts_the_bars_before_the_240_bottleneck(tmp_path):
    p = write(tmp_path / "lb.avi", letterbox(scene(360, 640), 45, 45))
    frames, info = decode_clip(p, 240, crop_borders=True)
    assert info.border_box is not None and min(frames.shape[1:3]) == 240
    gray = frames[0].mean(axis=2)
    assert gray[:3].mean() > 30 and gray[-3:].mean() > 30          # no black rows left
    plain, _ = decode_clip(p, 240)
    assert plain[0, :3].mean() < 5                                 # without the option they stay
    x = ClipLoader(get_config(num_frames=4)).load(p, False)
    assert x.shape == (3, 4, 224, 224)
    assert dark_border_fraction(plain[0]) > 0.2 and dark_border_fraction(frames[0]) == 0


def test_color_jitter_is_one_setting_per_clip_and_keeps_the_shape():
    rng = np.random.default_rng(0)
    clip = np.stack([np.full((32, 32, 3), 100, np.uint8)] * 6)
    out = color_jitter_clip(clip, rng, 25, (0.75, 1.25), (0.7, 1.4))
    assert out.shape == clip.shape and out.dtype == np.uint8
    assert len({int(f.mean()) for f in out}) == 1                  # same change in every frame
    means = {int(color_jitter_clip(clip, np.random.default_rng(s), 25, (0.75, 1.25),
                                   (0.7, 1.4)).mean()) for s in range(20)}
    assert len(means) > 8                                          # different clips, different light


def test_eval_input_is_never_jittered():
    clip = np.random.default_rng(0).integers(0, 255, (4, 240, 320, 3), dtype=np.uint8)
    cfg = ClipInputConfig(color_jitter_prob=1.0)
    a = spatial_pipeline(clip, cfg, train=False)
    b = spatial_pipeline(clip, cfg, train=False)
    assert np.array_equal(a, b)


def test_brightness_stops_being_a_reliable_cue():
    """'Fight' clips 40 grey levels brighter than 'non-fight' ones: brightness alone gives
    AUC 1.0 before training augmentation and much less after it."""
    rng = np.random.default_rng(0)
    cfg = ClipInputConfig(model_short_side=240, crop_size=240, degrade_prob=0, hflip_prob=0,
                          color_jitter_prob=1.0, brightness_shift=60)
    raw, aug, y = [], [], []
    for i in range(60):
        lab = i % 2
        clip = np.clip(rng.normal(100 + 40 * lab, 30, (2, 240, 320, 3)), 0, 255).astype(np.uint8)
        raw.append(frame_features(clip[0])["brightness"])
        out = spatial_pipeline(clip, cfg, train=True, rng=np.random.default_rng(i))
        aug.append(frame_features(out[0])["brightness"])
        y.append(lab)
    assert roc_auc(raw, y) == 1.0
    assert abs(roc_auc(aug, y) - 0.5) < abs(roc_auc(raw, y) - 0.5) - 0.2


@pytest.mark.parametrize("kw", [dict(color_jitter_prob=1.5), dict(brightness_shift=-1),
                                dict(contrast_range=(0, 1)), dict(gamma_range=(1.4, 0.7))])
def test_bad_jitter_config(kw):
    with pytest.raises(ValueError):
        ClipInputConfig(**kw)


def test_standardize_gives_every_clip_the_same_light_and_limits_the_gain():
    from fight_model.transforms import standardize_clip
    rng = np.random.default_rng(0)
    dark = np.clip(rng.normal(50, 20, (3, 64, 64, 3)), 0, 255).astype(np.uint8)
    bright = np.clip(rng.normal(180, 40, (3, 64, 64, 3)), 0, 255).astype(np.uint8)
    a, b = standardize_clip(dark, 115, 57), standardize_clip(bright, 115, 57)
    assert abs(a.mean() - b.mean()) < 6 and abs(a.mean() - 115) < 6
    flat = np.clip(rng.normal(15, 3, (3, 64, 64, 3)), 0, 255).astype(np.uint8)   # dark, flat night
    out = standardize_clip(flat, 115, 57, (0.5, 2.5))
    assert out.std() <= 2.5 * flat.std() + 1          # gain capped: noise not stretched x19


def test_quality_sweep_in_the_shortcut_check(tmp_path):
    import csv, json, subprocess, sys
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    rows = []
    for k in range(6):
        lab = "fight" if k % 2 == 0 else "non_fight"
        frames = scene(360, 640, 20, seed=k) if lab == "fight" else letterbox(scene(240, 320, 20, seed=k), 20, 20)
        p = write(tmp_path / f"v{k}.avi", frames)
        rows.append(dict(clip_id=f"c{k}", label=lab, clip_path=p, split="val"))
    csv_path = tmp_path / "c.csv"
    with open(csv_path, "w", newline="") as fh:
        w = csv.DictWriter(fh, ["clip_id", "label", "clip_path", "split"])
        w.writeheader()
        w.writerows(rows)
    res = subprocess.run([sys.executable, str(root / "scripts" / "check_shortcut.py"), "--csv", str(csv_path),
                          "--per-class", "0", "--out", str(tmp_path / "o"), "--quality-sides", "240", "180"],
                         capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    text = (tmp_path / "o" / "quality_sweep.md").read_text()
    assert "| 180 | model_eval |" in text and "| 240 | model_train |" in text
    assert "black_border" in (tmp_path / "o" / "shortcut_auc.md").read_text()


def test_bar_with_a_timestamp_written_in_it_is_still_cut():
    """RWF-2000 val: a non-fight clip had a top bar with '2012' in it and kept it."""
    frames = letterbox(scene(240, 320, 6), 24, 0)
    for f in frames:
        cv2.putText(f, "2012", (270, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (200, 200, 200), 1)
    box = content_box(frames)
    assert box is not None and abs(box[1] - 24) <= 2


def test_bar_measure_is_not_fooled_by_standardizing(tmp_path):
    """A black bar left in the frame must still count as a bar in the shortcut check."""
    import csv, subprocess, sys
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    rows = []
    for k in range(4):
        frames = letterbox(scene(240, 320, 10, seed=k), 30, 30)
        rows.append(dict(clip_id=f"c{k}", label="fight" if k % 2 else "non_fight",
                         clip_path=write(tmp_path / f"v{k}.avi", frames), split="val"))
    p = tmp_path / "c.csv"
    with open(p, "w", newline="") as fh:
        w = csv.DictWriter(fh, ["clip_id", "label", "clip_path", "split"])
        w.writeheader()
        w.writerows(rows)
    res = subprocess.run([sys.executable, str(root / "scripts" / "check_shortcut.py"), "--csv", str(p),
                          "--per-class", "0", "--out", str(tmp_path / "o"), "--keep-black-borders"],
                         capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    feats = list(csv.DictReader(open(tmp_path / "o" / "features.csv")))
    ev = [float(r["black_border"]) for r in feats if r["stage"] == "model_eval"]
    assert ev and min(ev) > 0.1            # the bars are still seen at the model input
