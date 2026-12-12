import numpy as np
import pytest

from fight_model.config import PRESETS, ClipInputConfig, get_config
from fight_model.data import ClipLoader
from fight_model.shortcut import frame_features
from fight_model.transforms import degrade_clip, normalize, spatial_pipeline


def test_every_source_resolution_gives_the_same_input_shape(make_video):
    loader = ClipLoader(get_config())
    shapes = set()
    for i, (w, h) in enumerate([(1920, 1080), (1280, 720), (320, 240), (398, 224), (406, 720)]):
        x = loader.load(str(make_video(f"v{i}.avi", w, h, 150)), train=False)
        shapes.add(x.shape)
        assert x.dtype == np.float32
    assert shapes == {(3, 16, 224, 224)}


def test_eval_is_deterministic_and_train_is_not(make_video):
    loader = ClipLoader(get_config())
    p = str(make_video(width=640, height=360))
    assert np.array_equal(loader.load(p, False), loader.load(p, False))
    a = loader.load(p, True, np.random.default_rng(1))
    b = loader.load(p, True, np.random.default_rng(2))
    assert a.shape == b.shape and not np.array_equal(a, b)
    assert np.array_equal(a, loader.load(p, True, np.random.default_rng(1)))


@pytest.mark.parametrize("name,shape", [
    ("x3d_s", (3, 13, 160, 160)), ("x3d_m", (3, 16, 224, 224)),
    ("r2plus1d_18", (3, 16, 112, 112)), ("videomae_base", (16, 3, 224, 224)),
])
def test_presets(make_video, name, shape):
    x = ClipLoader(PRESETS[name]).load(str(make_video(width=1280, height=720)), False)
    assert x.shape == shape


def test_multi_view_eval(make_video):
    cfg = get_config("x3d_m", eval_views=3)
    assert ClipLoader(cfg).load(str(make_video()), False).shape == (3, 3, 16, 224, 224)


def test_degrade_keeps_shape_and_lowers_sharpness():
    rng = np.random.default_rng(0)
    clip = rng.integers(0, 256, (4, 240, 320, 3), dtype=np.uint8)
    out = degrade_clip(clip, np.random.default_rng(0), 112, (35, 40))
    assert out.shape == clip.shape and out.dtype == np.uint8
    assert frame_features(out[0])["sharpness"] < frame_features(clip[0])["sharpness"]


def test_flip_and_crop_are_the_same_for_every_frame():
    clip = np.zeros((8, 240, 320, 3), np.uint8)
    clip[:, :, :20] = 255  # bright band on the left edge in every frame
    cfg = ClipInputConfig(model_short_side=240, crop_size=240, degrade_prob=0, hflip_prob=1.0)
    out = spatial_pipeline(clip, cfg, train=True, rng=np.random.default_rng(3))
    left = out[:, :, :10].mean(axis=(1, 2, 3))
    right = out[:, :, -10:].mean(axis=(1, 2, 3))
    # same decision in all frames: either every frame shows the band on the right or none
    assert len(set(np.round(left, 3))) == 1 and len(set(np.round(right, 3))) == 1


def test_normalize_values_and_layout():
    f = np.full((2, 4, 4, 3), 255, np.uint8)
    x = normalize(f, (0.45,) * 3, (0.225,) * 3, "CTHW")
    assert x.shape == (3, 2, 4, 4) and np.allclose(x, (1 - 0.45) / 0.225)
    assert normalize(f, (0,) * 3, (1,) * 3, "TCHW").shape == (2, 3, 4, 4)


@pytest.mark.parametrize("kw", [
    dict(sampling="dense"), dict(layout="NHWC"), dict(crop_size=300),
    dict(num_frames=0), dict(degrade_min_short_side=300), dict(jpeg_quality=(90, 10)),
    dict(spatial="letterbox"), dict(eval_crops=2),
])
def test_bad_config_is_refused(kw):
    with pytest.raises(ValueError):
        ClipInputConfig(**kw)


def test_unknown_preset():
    with pytest.raises(KeyError):
        get_config("i3d")


def test_three_crops_see_the_whole_width(make_video):
    cfg = get_config(num_frames=4, eval_crops=3)
    x = ClipLoader(cfg).load(str(make_video(width=1280, height=720, n_frames=30)), False)
    assert x.shape == (3, 3, 4, 224, 224)
    views = get_config("x3d_m", eval_views=2, eval_crops=3)
    assert ClipLoader(views).load(str(make_video("b.avi", 640, 360, 150)), False).shape[0] == 6
    clip = np.zeros((2, 256, 455, 3), np.uint8)
    clip[:, :, :5] = 255
    clip[:, :, -5:] = 128
    from fight_model.transforms import three_crops
    left, mid, right = three_crops(clip, 224)
    assert left[0, 0, 0, 0] == 255 and right[0, 0, -1, 0] == 128 and mid.max() == 0
    portrait = three_crops(np.zeros((1, 455, 256, 3), np.uint8), 224)
    assert all(c.shape == (1, 224, 224, 3) for c in portrait)
