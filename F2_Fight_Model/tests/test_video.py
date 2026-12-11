import numpy as np
import pytest

from fight_model.video import ClipReadError, decode_clip, iter_windows, probe, sample_indices


@pytest.mark.parametrize("w,h,expect", [
    (1280, 720, (240, 427)), (320, 240, (240, 320)), (1920, 1080, (240, 427)),
    (398, 224, (240, 426)), (406, 720, (426, 240)),  # portrait: width becomes 240
])
def test_decode_brings_every_resolution_to_the_quality_side(make_video, w, h, expect):
    frames, info = decode_clip(str(make_video(width=w, height=h, n_frames=30)), 240)
    assert frames.dtype == np.uint8 and frames.shape == (30, *expect, 3)
    assert (info.width, info.height) == (w, h)


def test_gray_video_becomes_three_channels(make_video):
    frames, _ = decode_clip(str(make_video(gray=True, n_frames=10)), 240)
    assert frames.shape[-1] == 3


def test_decoded_frames_keep_their_order(make_video):
    frames, _ = decode_clip(str(make_video(width=320, height=240, n_frames=150)), 240)
    marks = frames[:, 2:10, 2:10].mean(axis=(1, 2, 3))
    assert np.allclose(marks, np.arange(150), atol=4)


def test_bad_files_raise_clip_read_error(tmp_path, make_video):
    with pytest.raises(ClipReadError):
        decode_clip(str(tmp_path / "missing.avi"), 240)
    junk = tmp_path / "junk.avi"
    junk.write_bytes(b"not a video" * 100)
    with pytest.raises(ClipReadError):
        decode_clip(str(junk), 240)
    with pytest.raises(ClipReadError, match="longer than"):
        decode_clip(str(make_video(n_frames=100, width=64, height=48)), 48, max_seconds=2.0)


def test_probe_reads_fps(make_video):
    info = probe(str(make_video(fps=25, n_frames=5, width=64, height=48)))
    assert info.fps == pytest.approx(25) and info.fps_reported


def test_uniform_eval_covers_the_whole_clip():
    (idx,) = sample_indices(150, 16, "uniform")
    assert len(idx) == 16 and idx[0] < 10 and idx[-1] > 140
    assert np.all(np.diff(idx) > 0)
    edges = np.linspace(0, 150, 17)
    assert np.all((idx >= np.floor(edges[:-1])) & (idx < np.ceil(edges[1:])))
    (again,) = sample_indices(150, 16, "uniform")
    assert np.array_equal(idx, again)  # evaluation is deterministic


def test_uniform_train_is_random_but_stays_in_segments():
    rng = np.random.default_rng(0)
    a, = sample_indices(150, 16, "uniform", train=True, rng=rng)
    b, = sample_indices(150, 16, "uniform", train=True, rng=rng)
    assert not np.array_equal(a, b)
    edges = np.linspace(0, 150, 17)
    for idx in (a, b):
        assert np.all((idx >= np.floor(edges[:-1])) & (idx < np.ceil(edges[1:])))


def test_short_clip_never_indexes_past_the_end():
    for train in (False, True):
        for mode in ("uniform", "stride"):
            for v in sample_indices(5, 16, mode, frame_stride=5, train=train,
                                    rng=np.random.default_rng(1)):
                assert v.min() >= 0 and v.max() <= 4 and len(v) == 16


def test_stride_sampling_views():
    (v,) = sample_indices(150, 16, "stride", frame_stride=5)
    assert np.all(np.diff(v) == 5) and v[0] == (150 - 76) // 2
    views = sample_indices(150, 16, "stride", frame_stride=5, eval_views=3)
    assert len(views) == 3 and views[0][0] == 0 and views[-1][-1] == 149
    starts = {sample_indices(150, 16, "stride", frame_stride=5, train=True,
                             rng=np.random.default_rng(s))[0][0] for s in range(20)}
    assert len(starts) > 5 and max(starts) <= 150 - 76


def test_sliding_windows_5s_every_1s(make_video):
    path = str(make_video(n_frames=360, width=64, height=48))  # 12 s
    wins = list(iter_windows(path, 48))
    assert [round(w.start_s, 3) for w in wins] == [0, 1, 2, 3, 4, 5, 6, 7]
    assert all(len(w.frames) == 150 and w.end_s - w.start_s == pytest.approx(5) for w in wins)


def test_sliding_windows_add_a_final_window_for_the_tail(make_video):
    wins = list(iter_windows(str(make_video(n_frames=375, width=64, height=48)), 48))  # 12.5 s
    assert wins[-1].end_s == pytest.approx(12.5) and len(wins[-1].frames) == 150
    assert len(wins) == 9


def test_short_video_gives_one_window(make_video):
    wins = list(iter_windows(str(make_video(n_frames=90, width=64, height=48)), 48))
    assert len(wins) == 1 and wins[0].start_s == 0 and wins[0].end_s == pytest.approx(3)
