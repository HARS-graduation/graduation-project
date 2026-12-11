import csv

import numpy as np
import pytest

from fight_model.config import get_config
from fight_model.data import FightClipDataset, load_clips, missing_files, rebase_path

# exact header of Ahmed's clips_rwf_split*.csv (F1.3, 2026-12-10)
HEADER = ["group_id", "source_video", "source_dataset", "negative_subtype", "num_people", "view",
          "quality_note", "license_ok", "official_split", "clip_id", "start_s", "end_s", "label",
          "fight_overlap_s", "clip_path", "split"]


def write_csv(path, rows, header=HEADER):
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, header)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in header})
    return path


def row(cid, label, split, path, subtype=""):
    return dict(group_id="rwf2000:" + cid, source_dataset="rwf2000", clip_id=cid, label=label,
                split=split, clip_path=path, negative_subtype=subtype)


def test_load_filters_rebases_and_maps_labels(tmp_path):
    p = write_csv(tmp_path / "c.csv", [
        row("a", "fight", "train", "/content/RWF-2000/RWF-2000/train/Fight/a.avi"),
        row("b", "non_fight", "train", "/content/RWF-2000/RWF-2000/train/NonFight/b.avi", "crowd"),
        row("c", "uncertain", "train", "/content/RWF-2000/x/c.avi"),
        row("d", "fight", "val", "/content/RWF-2000/RWF-2000/val/Fight/d.avi"),
    ])
    recs = load_clips(str(p), splits=["train"], old_prefix="/content/RWF-2000",
                      new_prefix="/data/rwf")
    assert [r.clip_id for r in recs] == ["a", "b"]
    assert [r.label for r in recs] == [1, 0]
    assert recs[0].path == "/data/rwf/RWF-2000/train/Fight/a.avi"
    assert recs[1].negative_subtype == "crowd" and recs[1].group_id == "rwf2000:b"
    assert len(load_clips(str(p))) == 3                       # uncertain dropped
    assert len(load_clips(str(p), keep_uncertain=True)) == 4


def test_rebase_leaves_other_paths_alone():
    assert rebase_path("/other/x.avi", "/content/RWF-2000", "/d") == "/other/x.avi"
    assert rebase_path("/content/RWF-2000/x.avi", None, None) == "/content/RWF-2000/x.avi"


@pytest.mark.parametrize("rows,header,msg", [
    ([row("a", "fihgt", "train", "x")], HEADER, "unknown label"),
    ([row("a", "fight", "train", "x"), row("a", "fight", "train", "y")], HEADER, "duplicate"),
    ([], [h for h in HEADER if h != "clip_path"], "missing columns"),
])
def test_bad_csv_is_refused(tmp_path, rows, header, msg):
    p = write_csv(tmp_path / "bad.csv", rows, header)
    with pytest.raises(ValueError, match=msg):
        load_clips(str(p))


def test_dataset_items_and_seeding(tmp_path, make_video):
    v1 = make_video("f.avi", 1280, 720)
    v2 = make_video("n.avi", 320, 240, seed=1)
    p = write_csv(tmp_path / "c.csv", [row("f", "fight", "train", str(v1)),
                                      row("n", "non_fight", "train", str(v2))])
    recs = load_clips(str(p))
    assert missing_files(recs) == []
    cfg = get_config(num_frames=8)
    ds = FightClipDataset(recs, cfg, train=True, seed=7)
    assert len(ds) == 2 and ds.class_counts() == {"non_fight": 1, "fight": 1}
    item = ds[0]
    assert item["video"].shape == (3, 8, 224, 224) and item["label"] == 1 and item["clip_id"] == "f"
    assert np.array_equal(ds[0]["video"], item["video"])     # same seed, epoch, index
    ds.set_epoch(1)
    assert not np.array_equal(ds[0]["video"], item["video"])  # new epoch, new augmentation
    unseeded = FightClipDataset(recs, cfg, train=True)
    assert not np.array_equal(unseeded[0]["video"], unseeded[0]["video"])
    ev = FightClipDataset(recs, cfg, train=False)
    assert np.array_equal(ev[1]["video"], ev[1]["video"])


def test_missing_files_are_listed(tmp_path):
    p = write_csv(tmp_path / "c.csv", [row("a", "fight", "train", str(tmp_path / "nope.avi"))])
    assert missing_files(load_clips(str(p))) == [str(tmp_path / "nope.avi")]


def test_build_cache_script_end_to_end(tmp_path, make_video):
    """Cache from an F1.3-style CSV, then train from the cached CSV."""
    import subprocess, sys, json
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    src = tmp_path / "content" / "RWF-2000"
    (src / "val").mkdir(parents=True)
    import shutil
    rows = []
    for cid, lab, (w, h) in [("f1", "fight", (640, 360)), ("n1", "non_fight", (320, 240)),
                             ("u1", "uncertain", (320, 240))]:
        v = make_video(cid + ".avi", w, h, 60)
        shutil.move(str(v), src / "val" / (cid + ".avi"))
        rows.append(row(cid, lab, "val", f"/content/RWF-2000/val/{cid}.avi"))
    p = write_csv(tmp_path / "split.csv", rows)
    out = tmp_path / "cache"
    cmd = [sys.executable, str(root / "scripts" / "build_cache.py"), "--csv", str(p),
           "--out-dir", str(out), "--new-prefix", str(src), "--workers", "1"]
    assert subprocess.run(cmd, capture_output=True).returncode == 0
    rep = json.loads((out / "cache_report.json").read_text())
    assert rep["cached"] == 2 and rep["failed"] == 0                      # uncertain skipped
    recs = load_clips(str(out / "clips_cached.csv"))
    assert missing_files(recs) == [] and all(Path(r.path).is_absolute() for r in recs)
    assert recs[0].extra["orig_height"] == "360"
    ds = FightClipDataset(recs, get_config(num_frames=8), train=True, seed=0)
    assert ds[0]["video"].shape == (3, 8, 224, 224)
