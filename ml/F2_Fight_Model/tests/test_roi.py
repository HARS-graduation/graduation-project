import csv
import json
import subprocess
import sys
import textwrap
from pathlib import Path

import cv2
import numpy as np
import pytest

from fight_model.config import get_config
from fight_model.data import ClipLoader, FightClipDataset, load_clips
from fight_model.roi import (RoiConfig, TrackBox, TrackFrame, are_close, expand_box,
                             find_groups, frames_in_window, load_tracking_jsonl, people_box,
                             window_inputs)
from fight_model.video import decode_clip, iter_windows

ROOT = Path(__file__).resolve().parents[1]
W, H, N = 1920, 1080, 90


def scene_boxes(i, n=N):
    """Persons in frame i: 1 and 2 walk towards each other, meet half-way through the clip
    and stay together (a 'fight'); 3 stands far away on the left. Small people (~110 px),
    like a high college camera."""
    t = min(1.0, 2 * i / (n - 1))
    a = (1300 + 150 * t, 600, 1345 + 150 * t, 710)     # id 1
    b = (1700 - 150 * t, 600, 1745 - 150 * t, 710)     # id 2
    c = (100, 300, 145, 410)                           # id 3, alone
    return {1: a, 2: b, 3: c}


def make_scene(tmp_path, name="cam.avi"):
    path = tmp_path / name
    vw = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 30, (W, H))
    jsonl = tmp_path / (Path(name).stem + ".jsonl")
    with open(jsonl, "w") as fh:
        for i in range(N):
            f = np.full((H, W, 3), 90, np.uint8)
            tracks = []
            for tid, (x1, y1, x2, y2) in scene_boxes(i).items():
                color = {1: (0, 0, 255), 2: (0, 255, 0), 3: (255, 0, 0)}[tid]
                cv2.rectangle(f, (int(x1), int(y1)), (int(x2), int(y2)), color, -1)
                tracks.append({"track_id": tid, "global_id": None, "bbox": [x1, y1, x2, y2],
                               "confidence": 0.9, "class_name": "person"})
            vw.write(f)
            fh.write(json.dumps({"camera_id": "CAM-001", "timestamp": "x", "frame_id": i + 1,
                                 "frame_width": W, "frame_height": H, "tracks": tracks}) + "\n")
    vw.release()
    return path, jsonl


def test_close_rule():
    a = (0, 0, 40, 100)
    assert are_close(a, (60, 0, 100, 100), 1.0)        # centres 60 px apart, height 100
    assert not are_close(a, (200, 0, 240, 100), 1.0)


def test_groups_find_the_pair_and_ignore_the_lonely_person(tmp_path):
    _, jsonl = make_scene(tmp_path)
    frames = load_tracking_jsonl(str(jsonl))
    assert len(frames) == N and frames[0].frame_id == 1 and len(frames[0].tracks) == 3
    groups = find_groups(frames)
    assert len(groups) == 1 and groups[0].track_ids == (1, 2)
    x1, y1, x2, y2 = groups[0].box
    assert x2 - x1 == y2 - y1                                    # square
    assert x1 <= 1450 and x2 >= 1595 and y1 <= 600 and y2 >= 710  # both people where they meet
    assert x1 > 1300                     # the walking path before they met is not included
    assert x1 > 145                                               # person 3 left out
    assert groups[0].near_frames > 0


def test_no_group_when_people_only_pass_by():
    frames = [TrackFrame(i + 1, W, H, [TrackBox(1, (500, 500, 540, 600)),
                                       TrackBox(2, (520, 500, 560, 600) if i == 5 else (1500, 500, 1540, 600))])
              for i in range(60)]
    assert find_groups(frames) == []                 # close in 1 frame only
    assert people_box(frames) is not None
    assert people_box([TrackFrame(1, W, H, [])]) is None


def test_expand_box_stays_inside_the_frame():
    assert expand_box((0, 0, 100, 200), 1920, 1080, 0.25, True) == (0, 0, 300, 300)
    x1, y1, x2, y2 = expand_box((1800, 900, 1910, 1070), 1920, 1080, 0.25, True)
    assert x2 <= 1920 and y2 <= 1080 and x2 - x1 == y2 - y1
    assert expand_box((0, 0, 1900, 1000), 1920, 1080, 0.25, True) == (410, 0, 1490, 1080)


def test_roi_makes_small_people_big(tmp_path):
    """The point of the ROI: people are ~110 px in a 1080p frame."""
    video, jsonl = make_scene(tmp_path)
    full, _ = decode_clip(str(video), 240)
    g = find_groups(load_tracking_jsonl(str(jsonl)))[0]
    roi, _ = decode_clip(str(video), 240, roi=g.box)
    assert min(roi.shape[1:3]) == 240 and min(full.shape[1:3]) == 240

    def person_height(frames):            # frames are RGB: red = id 1; last frame (together)
        mask = (frames[-1, :, :, 0] > 200) & (frames[-1, :, :, 1] < 60)
        rows = np.where(mask.any(axis=1))[0]
        return rows.max() - rows.min() + 1

    h_full, h_roi = person_height(full), person_height(roi)
    assert h_full < 30 and h_roi > 3 * h_full


def test_windows_keep_full_frames_and_crop(tmp_path):
    video, jsonl = make_scene(tmp_path)
    wins = list(iter_windows(str(video), 240, window_s=2, stride_s=1, keep_full=True))
    assert wins[0].full_size == (W, H) and len(wins[0].full_jpeg) == 60
    assert wins[0].first_frame_id == 1 and wins[1].first_frame_id == 31
    crop = wins[0].crop((1200, 500, 1900, 1080), 240)
    assert crop.shape[0] == 60 and min(crop.shape[1:3]) == 240
    with pytest.raises(ValueError):
        list(iter_windows(str(video), 240, window_s=2))[0].crop((0, 0, 10, 10), 240)
    track = load_tracking_jsonl(str(jsonl))
    assert [f.frame_id for f in frames_in_window(track, 1.0, 2.0, 30)] == list(range(31, 61))


def test_window_inputs_for_live_inference(tmp_path):
    video, jsonl = make_scene(tmp_path)
    track = load_tracking_jsonl(str(jsonl))
    loader = ClipLoader(get_config(num_frames=8))
    win = next(iter_windows(str(video), 240, window_s=3, stride_s=1, keep_full=True))
    out = window_inputs(win, track, 30, loader)
    assert len(out) == 1 and out[0][0].track_ids == (1, 2)
    assert out[0][1].shape == (3, 8, 224, 224)
    lonely = [TrackFrame(f.frame_id, W, H, [t for t in f.tracks if t.track_id == 3]) for f in track]
    assert window_inputs(win, lonely, 30, loader, fallback="skip") == []
    (g, x), = window_inputs(win, lonely, 30, loader, fallback="people")
    assert g is None and x.shape == (3, 8, 224, 224)
    with pytest.raises(ValueError):
        window_inputs(win, lonely, 30, loader, fallback="nope")


HEADER = ["group_id", "source_dataset", "negative_subtype", "clip_id", "label", "clip_path", "split"]


def test_roi_cache_end_to_end(tmp_path):
    """track files -> build_cache --tracks-dir -> cached CSV with ROI columns -> dataset."""
    sys.path.insert(0, str(ROOT / "scripts"))
    from build_cache import safe_name
    video, jsonl = make_scene(tmp_path)
    tracks = tmp_path / "tracks"
    tracks.mkdir()
    rows = []
    for cid, lab in [("rwf:a", "fight"), ("rwf:b", "non_fight")]:
        rows.append(dict(group_id=cid, source_dataset="rwf2000", negative_subtype="", clip_id=cid,
                         label=lab, clip_path=str(video), split="train"))
    lines = jsonl.read_text().splitlines()
    (tracks / safe_name("rwf:a", ".jsonl")).write_text("\n".join(lines) + "\n")
    lonely = []
    for ln in lines:
        o = json.loads(ln)
        o["tracks"] = [t for t in o["tracks"] if t["track_id"] == 3]
        lonely.append(json.dumps(o))
    (tracks / safe_name("rwf:b", ".jsonl")).write_text("\n".join(lonely) + "\n")
    csv_path = tmp_path / "split.csv"
    with open(csv_path, "w", newline="") as fh:
        w = csv.DictWriter(fh, HEADER)
        w.writeheader()
        w.writerows(rows)
    out = tmp_path / "cache"
    cmd = [sys.executable, str(ROOT / "scripts" / "build_cache.py"), "--csv", str(csv_path),
           "--out-dir", str(out), "--tracks-dir", str(tracks), "--workers", "1"]
    res = subprocess.run(cmd, capture_output=True, text=True)
    assert res.returncode == 0, res.stdout + res.stderr
    rep = json.loads((out / "cache_report.json").read_text())
    assert rep["roi"]["modes"] == {"group": 1, "people": 1, "full": 0}
    assert rep["roi"]["mode_by_label"]["fight"]["group"] == 1
    recs = {r.clip_id: r for r in load_clips(str(out / "clips_cached.csv"))}
    assert recs["rwf:a"].extra["roi_track_ids"] == "1 2"
    assert recs["rwf:b"].extra["roi_mode"] == "people"
    ds = FightClipDataset(list(recs.values()), get_config(num_frames=4), train=False)
    assert ds[0]["video"].shape == (3, 4, 224, 224)
    # shortcut check reads the ROI columns
    res = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_shortcut.py"), "--csv",
                          str(out / "clips_cached.csv"), "--per-class", "0", "--out", str(tmp_path / "sc")],
                         capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    assert "roi_area_fraction" in (tmp_path / "sc" / "shortcut_auc.md").read_text()
    # missing track file -> reported as a failure, not a crash
    (tracks / safe_name("rwf:b", ".jsonl")).unlink()
    res = subprocess.run(cmd[:-2] + ["--out-dir", str(tmp_path / "cache2"), "--workers", "1"],
                         capture_output=True, text=True)
    rep2 = json.loads((tmp_path / "cache2" / "cache_report.json").read_text())
    assert res.returncode == 1 and rep2["failed"] == 1 and "track_clips" in rep2["failures"][0]["error"]


def test_track_clips_script_with_a_fake_task2_package(tmp_path):
    """Checks the wiring of scripts/track_clips.py to ml/Task_2_Person_Detection without YOLO."""
    t2 = tmp_path / "Task_2_Person_Detection"
    (t2 / "person_detection").mkdir(parents=True)
    (t2 / "scripts").mkdir()
    (t2 / "configs").mkdir()
    (t2 / "configs" / "detector.yaml").write_text("x")
    (t2 / "person_detection" / "__init__.py").write_text("")
    (t2 / "person_detection" / "adaptive.py").write_text(textwrap.dedent("""
        from pathlib import Path
        def auto_imgsz(w, h=None): return 640
        def probe_video(src): return 320, 240, 30.0
        def tracker_yaml_for(base, sec, fps, out):
            p = Path(out) / 'tracker.yaml'; p.write_text('track_buffer: 90'); return p
    """))
    (t2 / "person_detection" / "detector.py").write_text(textwrap.dedent("""
        class DetectorConfig:
            model = 'yolo11m.pt'; imgsz = 640
            @classmethod
            def from_yaml(cls, p): return cls()
            def to_dict(self): return {'model': self.model}
    """))
    (t2 / "person_detection" / "tracking_pipeline.py").write_text(textwrap.dedent("""
        class _Det:
            def __init__(self, c): self.config = c
        class TrackingPipeline:
            def __init__(self, yaml, schema, cfg): self.detector = _Det(cfg)
            def run(self, src, camera_id='x'):
                if 'bad' in src: raise IOError('cannot open')
                for i in range(3):
                    yield {'frame_id': i + 1, 'frame_width': 320, 'frame_height': 240,
                           'tracks': [{'track_id': 1, 'bbox': [1, 2, 3, 4], 'confidence': .9}]}
    """))
    (t2 / "scripts" / "run_pipeline.py").write_text(textwrap.dedent("""
        DEFAULT_TRACK_BUFFER_SEC = 3.0
        DEFAULT_TRACKER = 'botsort.yaml'
        def find_schema(x): return 'schema.json'
    """))
    csv_path = tmp_path / "s.csv"
    with open(csv_path, "w", newline="") as fh:
        w = csv.DictWriter(fh, HEADER)
        w.writeheader()
        w.writerow(dict(clip_id="rwf:a", label="fight", clip_path="/v/a.avi", split="train"))
        w.writerow(dict(clip_id="rwf:bad", label="fight", clip_path="/v/bad.avi", split="train"))
        w.writerow(dict(clip_id="rwf:u", label="uncertain", clip_path="/v/u.avi", split="train"))
    out = tmp_path / "tracks"
    cmd = [sys.executable, str(ROOT / "scripts" / "track_clips.py"), "--csv", str(csv_path),
           "--tracks-dir", str(out), "--task2-dir", str(t2)]
    res = subprocess.run(cmd, capture_output=True, text=True)
    assert res.returncode == 1, res.stderr                    # one clip failed
    frames = load_tracking_jsonl(str(out / "rwf__a.jsonl"))
    assert len(frames) == 3 and frames[0].tracks[0].box == (1, 2, 3, 4)
    rep = json.loads((out / "track_report.json").read_text())
    assert rep["clips"] == 2 and rep["tracked_now"] == 1 and len(rep["failed"]) == 1
    res = subprocess.run(cmd, capture_output=True, text=True)  # resume: 'a' is skipped
    assert json.loads((out / "track_report.json").read_text())["tracked_now"] == 0


def test_a_crowd_does_not_chain_into_one_giant_group():
    """10 people walking side by side (like the palace video): every neighbour is close,
    but no group may grow beyond ~4 person heights."""
    frames = [TrackFrame(i + 1, W, H, [TrackBox(k, (100 + 60 * k + 2 * i, 500, 140 + 60 * k + 2 * i, 600))
                                       for k in range(10)]) for i in range(60)]
    groups = find_groups(frames)
    assert groups, "close neighbours must still give groups"
    for g in groups:
        x1, y1, x2, y2 = g.box
        assert max(x2 - x1, y2 - y1) <= 4.0 * 100 * 1.5 + 2   # 4 heights + 25 % margin each side
        assert len(g.track_ids) < 10
    assert len(groups) <= RoiConfig().max_groups


def test_three_person_fight_stays_one_group():
    frames = [TrackFrame(i + 1, W, H, [TrackBox(1, (500, 500, 540, 600)), TrackBox(2, (560, 500, 600, 600)),
                                       TrackBox(3, (620, 500, 660, 600))]) for i in range(30)]
    (g,) = find_groups(frames)
    assert g.track_ids == (1, 2, 3)


def test_boxes_are_scaled_when_tracking_ran_on_a_resized_copy(tmp_path):
    from fight_model.roi import scale_box
    assert scale_box((100, 50, 200, 150), (848, 464), (1696, 928)) == (200, 100, 400, 300)
    video, jsonl = make_scene(tmp_path)              # video 1920x1080
    half = []
    for ln in jsonl.read_text().splitlines():        # tracking written at half size
        o = json.loads(ln)
        o["frame_width"], o["frame_height"] = W // 2, H // 2
        for t in o["tracks"]:
            t["bbox"] = [v / 2 for v in t["bbox"]]
        half.append(o)
    from fight_model.roi import parse_tracking_line
    track = [parse_tracking_line(o) for o in half]
    loader = ClipLoader(get_config(num_frames=4))
    win = next(iter_windows(str(video), 240, window_s=3, stride_s=1, keep_full=True))
    full_scale = window_inputs(win, load_tracking_jsonl(str(jsonl)), 30, loader)
    half_scale = window_inputs(win, track, 30, loader)
    assert half_scale[0][0].track_ids == (1, 2)
    # same people end up in the crop whichever size the tracking used
    assert np.abs(full_scale[0][1] - half_scale[0][1]).mean() < 0.15
