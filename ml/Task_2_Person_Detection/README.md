# Tasks 2.1 – 2.4: Person Detection

**Owner:** Rahaf | **Depends on:** 1.1, 1.2 (Ahmed), 1.3 (Mahmoud), 3.1 (Rana) | **Feeds:** 3.4, 3.5 (Rana), 6.1, 6.2 (Mohamed Ezzat)

| Task | Status |
|---|---|
| 2.1 Model Selection & Setup (AI-1) | Done: **YOLO11m**, pretrained COCO, no training |
| 2.2 Video Input & Frame Preprocessing (AI-2) | Done: `person_detection/video_source.py` |
| 2.3 Detection Implementation & Box / Confidence Output (AI-3, AI-4) | Done: `person_detection/detector.py`, `schema.py` |
| 2.4 Detection Pipeline Integration with Tracker (AI-5) | Done and verified, waiting for team agreement on the detector threshold (see 4.3) |
| 2.5 Final Detection Pipeline (AI-7) | Next, after 3.4 |

## 1. Summary of decisions

| Decision | Value | Why (details below) |
|---|---|---|
| Model | `yolo11m.pt` (COCO, class 0 = person) | Highest AP50 (0.943) and precision of the 4 candidates; same model the tracker baseline was tuned on |
| Detector output threshold | **0.20** (baseline uses 0.25) | Same IDF1 and ID switches, fewer fragmentations (50 → 44), fewer missed boxes (397 → 375) |
| NMS IoU | 0.5, set explicitly | The Ultralytics default changed between versions; explicit = reproducible |
| Input size | 640 | Ultralytics default; the same value used in 1.3 / 3.1 |
| Box format | `x1,y1,x2,y2` internally, `x,y,w,h` (top-left) in files, original-frame pixels | Same as GT and Rana's `tracking_association.csv` |
| Frame numbering | starts at 1 | Same as `gt.txt` |
| Size filter | none in the detector | The 80 px rule is an *evaluation* rule (the GT does not label far-away people) |
| Ultralytics version | pinned `8.4.224` | Unpinned `pip install -U` can silently change results |

## 2. Task 2.2: Video input and preprocessing

`VideoSource(source, camera_id, frame_stride=1, max_width=None)` reads a **video file, an RTSP URL (MediaMTX), or a webcam** and yields `Frame` objects (`camera_id`, `frame_id`, `timestamp_ms`, BGR image, `scale`, and UTC time for live streams).

- **Files:** read in order, never drop frames. Frame N of our output is frame N of `gt.txt`. Timestamp = `(frame_id − 1) / fps`, which is exact and reproducible.
- **Live streams:** a background thread keeps only the **newest** frame. If inference is slower than the camera, a plain read loop falls behind real time (OpenCV buffers frames); for surveillance, a skipped frame is better than a late one. Frame ids follow the camera's counter, so gaps show the skipped frames (`dropped_frames`). Up to 5 reconnect attempts on read failure.
- **No resize by default.** The detector letterboxes to 640 internally and returns boxes in original pixels. Resizing here would lose small/far people. `max_width` exists only for very large streams; boxes are mapped back automatically.
- **Sampling:** `frame_stride` (default 1). Trackers degrade when the gap between processed frames grows, so we keep every frame unless compute forces otherwise.
- Grayscale frames are converted to 3 channels; empty/corrupt frames are skipped and counted (`read_errors`).

## 3. Task 2.1: Model selection

All candidates are pretrained on COCO ("Training from scratch" is in the Backlog). Each model was run once at conf 0.01 to get the full precision-recall curve, then evaluated against Ahmed's GT with the Task 1.3 rules (IoU 0.5, boxes below the height filter removed on both sides).

| Model | AP50 | Best F1 (thr) | P / R @0.25 | FP / FN @0.25 | ms / frame (CPU) |
|---|---|---|---|---|---|
| yolo11n | 0.901 | 0.877 (0.30) | 0.880 / 0.856 | 452 / 561 | 52 |
| yolo11s | 0.929 | 0.897 (0.35) | 0.875 / 0.892 | 496 / 420 | 126 |
| **yolo11m** | **0.943** | **0.933 (0.25)** | **0.958** / 0.908 | **154** / 357 | 323 |
| rtdetr-l | 0.922 | 0.872 (0.55) | 0.572 / **0.943** | 2744 / **223** | 769 |

Full numbers: `results/model_selection/model_selection.csv`, curves: `pr_curves.csv`.

**Why YOLO11m:**
1. Best AP50 and best F1. AP50 does not depend on a threshold, so it is the fair comparison.
2. Highest precision by far (154 FP vs 452+ for the other models).
3. The tracker baseline (1.3) and Rana's tracker (3.1) were tuned and evaluated with YOLO11m. Changing the detector would invalidate those results.

**Bias check.** The GT was pre-labelled with YOLO11m (Task 1.2), so YOLO11m could look better than it really is. That is why RT-DETR, a different architecture (transformer, no NMS), is included. RT-DETR finds more GT people (FN 223 vs 423), but it produces many extra boxes (some may be real people the GT skipped, others are duplicates). Its AP50 is still lower and it is 2.4× slower. The ranking is consistent, but this bias **cannot be fully ruled out** with a semi-automatic GT.

**Speed.** On this machine's CPU, YOLO11m runs at ~3 FPS (323 ms/frame), so it is **not real-time on CPU**. On a T4 GPU, Mahmoud measured ~30 FPS for YOLO11m + BoT-SORT together (Task 1.3). The proposal targets 4–6 cameras, so deployment needs a GPU. If none is available, `yolo11s` is the fallback (−0.014 AP50, ~2.6× faster). This trade-off is recorded for the risk register.

## 4. Task 2.4: Integration with the tracker

### 4.1 Design

Until now, detection and tracking ran in one call (`YOLO.track(...)`). `PersonTracker` (`person_detection/tracker_adapter.py`) separates them:

```
VideoSource ──Frame──▶ PersonDetector ──FrameDetections──▶ PersonTracker ──Track──▶ JSON (3.3)
```

It uses the **same BoT-SORT implementation and the same YAML** chosen in 1.3 (`../Task_1.3/botsort_noreid_90.yaml`, not copied, so there is one source of truth). Benefits: the detector can be changed or tuned without touching tracking code, and the tracker can be fed from any detector that respects `schema.py`.

### 4.2 Verification: identical to `YOLO.track`

`scripts/check_equivalence.py` runs the video both ways with the same settings (YOLO11m, conf 0.25) and compares every `(frame, track_id, box)`:

| | `YOLO.track` | Our pipeline |
|---|---|---|
| Track rows | 3565 | 3565 |
| Unique IDs | 44 | 44 |
| Rows that differ | 0 | 0 |
| Max box difference | 0.0 px | |

So the integration changes nothing by itself. Two bugs were found and fixed on the way: the NMS IoU default (see §1), and track boxes not being clipped to the frame border (`YOLO.track` clips them).

### 4.3 Experiment: detector threshold

The tracker YAML has `track_low_thresh: 0.1` and `track_high_thresh: 0.25`. BoT-SORT uses boxes between the two in a second association step, to keep existing tracks alive through occlusion (`tests/test_person_detection.py::test_tracker_adapter_uses_low_confidence_boxes_to_keep_tracks` demonstrates it). But the baseline calls the detector with `conf=0.25`, so **that second step never receives any box.**

Tracker and YAML unchanged; only the detector threshold varies (`scripts/threshold_experiment.py`):

| Detector conf | IDF1 | ID sw | Frag | MT | MOTA | FP | FN |
|---|---|---|---|---|---|---|---|
| 0.25 (baseline) | **0.773** | **26** | 50 | 18 | 0.872 | **73** | 397 |
| **0.20** | 0.772 | **26** | 44 | 18 | **0.873** | 91 | 375 |
| 0.15 | 0.770 | 27 | 36 | 19 | **0.873** | 134 | 333 |
| 0.10 | 0.722 | 28 | **33** | **20** | 0.854 | 220 | **321** |

Using the same selection rule as Task 1.3 (IDF1 first, a gap < 0.02 is a tie, then ID switches, then fragmentations, then MT):
- 0.25, 0.20 and 0.15 tie on IDF1 (within 0.003).
- On ID switches, 0.25 and 0.20 have 26, 0.15 has 27. → 0.15 is out.
- On fragmentations, 0.20 beats 0.25 (44 vs 50, −12%). → **0.20**
- 0.10 is out: IDF1 drops by 0.051.

**Cost:** +18 false-positive boxes over 329 frames, in exchange for 22 fewer missed boxes and 6 fewer track breaks.

**How strong is this evidence?** The gain is real but small. On the WhatsApp copy of the video (1024×576), the same experiment favored 0.15 instead. The difference between 0.15 and 0.20 is a single ID switch, which Task 1.3 already calls weak evidence. What is consistent across both versions of the video: 0.25 has the most fragmentations, 0.10 clearly hurts IDF1, and 0.15 to 0.20 keeps IDF1 while reducing track breaks. A second test video would make the choice firmer.

**Note for 1.3:** ByteTrack's main idea is exactly this low-confidence second step, so conf = 0.25 handicapped ByteTrack more than BoT-SORT. The 1.3 comparison (ByteTrack IDF1 0.744 vs BoT-SORT 0.735) could be re-run at the new threshold to confirm BoT-SORT is still the right choice.

⚠️ **Team decision needed.** This changes the baseline input chosen in 1.3, so it should be agreed with Mahmoud and Rana before 3.4. The adapter supports any value; 0.25 is one config line away (`configs/detector.yaml`).

## 5. Output format (Task 2.3)

`detections.jsonl`: one line per frame:
```json
{"camera_id": "cam-01", "frame_id": 1, "timestamp_ms": 0.0, "frame_size": [1280, 720],
 "detections": [{"bbox_xywh": [948.5, 219.56, 211.89, 493.2], "confidence": 0.9265, "class_id": 0}],
 "inference_ms": 318.5}
```
`det.txt`: MOT detection format `frame,-1,x,y,w,h,conf,-1,-1,-1` (id = −1, no tracking yet).

## 6. Handoff

### For Rana (3.4): answers to the list in your README

| You asked for | Answer |
|---|---|
| Model / weights | `yolo11m.pt` (downloaded automatically by Ultralytics) |
| Inference interface | `PersonDetector(DetectorConfig.from_yaml("configs/detector.yaml")).detect(frame) -> FrameDetections` |
| Person class ID | 0 (COCO) |
| Box format | `FrameDetections.to_array()` → `(N,6)` `[x1,y1,x2,y2,conf,cls]`, original-frame pixels |
| Confidence | per box, `Detection.confidence` |
| Recommended threshold | 0.20 at the detector output (see 4.3), and let BoT-SORT split high/low |
| Preprocessing | none needed beyond `VideoSource`; the detector letterboxes internally |
| Dependencies | `requirements.txt` |

And the tracker side is already wired: `PersonTracker(yaml).update(frame_detections, frame.image) -> [Track]`, which gives the same results as your current `model.track` (4.2). 2.4 and 3.4 overlap in the sheet; suggestion: you own `tracker_adapter.py` from here on (lifecycle manager, JSON 3.3), and I own everything up to `FrameDetections`.

**Note:** your 3.1 run used a compressed 848×464 copy, while the GT is 1280×720. Box coordinates must be scaled before comparing with `gt.txt`, and not by one factor: the aspect ratio also changed (x ×1.509, y ×1.552). Re-running on the original video is simpler and safer.

### For Mohamed Gehad (4.1 / 4.3)
Each frame already carries `camera_id`, `frame_id`, `timestamp_ms` (video position) and, for live streams, `wallclock_utc` (ISO-8601). Boxes are `x,y,w,h` in pixels with `frame_size` included, so the frontend can scale overlays to any player size.

### For Mohamed Ezzat (6.1 / 6.2)
`python -m pytest tests -q` (16 tests: video input, schema, metrics, detector, tracker adapter). Detection metrics: `scripts/select_model.py`; tracking metrics: `scripts/threshold_experiment.py`.

## 7. How to run

```bash
pip install -r requirements.txt

# detection on a video / stream (+ preview video)
python scripts/run_detection.py --source palace.mp4 --out results/run_palace --preview
python scripts/run_detection.py --source rtsp://localhost:8554/cam1 --out results/live --max-frames 300

# detection + tracking demo video (IDs and trails)
python scripts/run_tracking_demo.py --source palace.mp4 --out results/demo

# 2.1 model selection, 2.4 threshold experiment, 2.4 equivalence check
python scripts/select_model.py --video palace.mp4 --gt palace/gt/gt.txt --out results/model_selection
python scripts/threshold_experiment.py --video palace.mp4 --gt palace/gt/gt.txt --out results/threshold_experiment
python scripts/check_equivalence.py --video palace.mp4 --out results/equivalence

python -m pytest tests -q
```
`gt.txt` is in `../task1.2_package.zip`.

**Colab:** open [`Run_Task_2_Colab.ipynb` in Colab](https://colab.research.google.com/github/HARS-graduation/graduation-project/blob/main/ml/Task_2_Person_Detection/Run_Task_2_Colab.ipynb), select a T4 GPU runtime and run the cells in order. It clones the repo, asks only for `palace.mp4`, runs the tests, the detector and the detection + tracking demo, shows both videos, and can re-run all experiments on the GPU.

## 8. Files

| Path | Content |
|---|---|
| `person_detection/video_source.py` | 2.2 video input & preprocessing |
| `person_detection/detector.py` | 2.1 / 2.3 detector + config |
| `person_detection/schema.py` | Output contract (`Detection`, `FrameDetections`) |
| `person_detection/tracker_adapter.py` | 2.4 detector → BoT-SORT |
| `person_detection/metrics.py`, `track_metrics.py` | Detection (AP50, P/R/F1) and tracking (motmetrics) evaluation |
| `configs/detector.yaml` | All detector / video settings |
| `scripts/` | `run_detection.py`, `run_tracking_demo.py`, `select_model.py`, `threshold_experiment.py`, `check_equivalence.py` |
| `tests/test_person_detection.py` | 16 unit tests |
| `Run_Task_2_Colab.ipynb` | Run and review everything in Colab (T4) |
| `results/model_selection/` | 2.1 tables and PR curves |
| `results/threshold_experiment/` | 2.4 table + tracks at conf 0.20 |
| `results/equivalence/equivalence.json` | 2.4 verification |
| `results/run_palace/` | Final detections on palace (`detections.jsonl`, `det.txt`, `preview.mp4`, `run_info.json`) |

## 9. Limitations

- All results use the original `palace.mp4` (1280×720, 329 frames, 5.9 MB, the same file as Task 1.1). An earlier run on a WhatsApp-compressed copy (1024×576) gave the same model ranking but a different best threshold (0.15), see 4.3.
- Task 1.3 ran on JPEG frames extracted from the video with a possibly different Ultralytics version, so our absolute numbers (e.g. IDF1 0.773 at conf 0.25) are **not comparable** with Mahmoud's table (0.735). Only comparisons *within* one table are valid.
- **One short video** (329 frames, 21 people). Differences of a few boxes or one or two switches are weak evidence, as already noted in 1.3.
- **Semi-automatic GT built with YOLO11m**: possible bias in favor of YOLO11m (see §3). The GT also interpolates people through occlusion; no detector can see a fully hidden person, so some FN are unavoidable.
- FPS here was measured on a **2-core CPU without GPU**; GPU speed must be measured in Colab (T4) to compare with 1.3.
- The live-stream path (RTSP) was implemented but tested only with files; it needs a test against MediaMTX once streaming is set up.
- Ultralytics is licensed under **AGPL-3.0**; this must be mentioned in the project documentation.
