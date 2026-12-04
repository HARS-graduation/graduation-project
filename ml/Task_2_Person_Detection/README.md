# Tasks 2.1 – 2.5: Person Detection and Final Pipeline

**Owner:** Rahaf | **Depends on:** 1.1, 1.2 (Ahmed), 1.3 (Mahmoud), 3.1 (Rana) | **Feeds:** 3.4, 3.5 (Rana), 6.1, 6.2 (Mohamed Ezzat)

| Task | Status |
|---|---|
| 2.1 Model Selection & Setup (AI-1) | Done: **YOLO11m**, pretrained COCO, no training |
| 2.2 Video Input & Frame Preprocessing (AI-2) | Done: `person_detection/video_source.py` |
| 2.3 Detection Implementation & Box / Confidence Output (AI-3, AI-4) | Done: `person_detection/detector.py`, `schema.py` |
| 2.4 Detection Pipeline Integration with Tracker (AI-5) | Done and verified; detector conf 0.20 adopted in Rana's final pipeline (4.3) |
| 2.5 Final Detection Pipeline (AI-7) | Done: `scripts/run_pipeline.py`, evaluated on the original video and tested live against the backend (section 5) |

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

## 5. Task 2.5: Final pipeline

### 5.1 What it is
One command runs the whole AI side of single-camera tracking, from a video or stream to the JSON the backend receives:

```
video / RTSP / webcam
  → VideoSource            2.2 (Rahaf)
  → PersonDetector         2.1 / 2.3 (Rahaf)            configs/detector.yaml
  → IntegratedTracker      2.4 (Rahaf) + 3.2 / 3.4 (Rana)  BoT-SORT, ../Task_1.3/botsort_noreid_90.yaml
  → TrackingJSONFormatter  3.3 (Rana)                    validated against the backend contract (4.1)
  → tracking.jsonl and / or POST /api/v1/tracking/ingest  4.2 (Mohamed Gehad)
```

```bash
python scripts/run_pipeline.py --source palace.mp4 --out results/final_pipeline
python scripts/run_pipeline.py --source palace.mp4 --out results/run --post http://127.0.0.1:8000 --ensure-camera
python scripts/run_pipeline.py --source rtsp://localhost:8554/cam1 --camera-id CAM-001 --out results/live --post http://127.0.0.1:8000
```

| Output | Content |
|---|---|
| `tracking.jsonl` | One validated `TrackingFrameIngest` per frame: exactly what the backend receives |
| `tracks_mot.txt` | Same tracks in MOT format, for evaluation (1.4 / 1.5 / 6.2) |
| `lifecycle_events.csv` | NEW / ACTIVE / LOST / RECOVERED / REMOVED events (Rana's lifecycle manager) |
| `summary.json` | The configuration **actually used** (detector, tracker YAML + hash, schema + hash, Ultralytics version, device), counts, speed, backend result |
| `pipeline_demo.mp4` | With `--video`: boxes, IDs and trails |

Options: `--camera-id`, `--recording-start` (time of the first frame of a recorded video; default now, UTC), `--post` / `--api-key` / `--ensure-camera` (send to the backend), `--max-frames`.

**Any video, no settings.** Two settings depend on the video and adapt automatically (`person_detection/adaptive.py`), in `run_pipeline.py`, `run_tracking_demo.py` and `run_detection.py`:

| Setting | Why it depends on the video | Rule |
|---|---|---|
| Detector input size | The detector shrinks each frame to this size. palace (1280 px) at 640 is a 2× shrink; a 1920 px camera at 640 would be 3×, and far-away people get too small | About half the longest side, multiple of 32, 640–1280: 640 for palace, 960 for 1920 px or vertical phone video, 1280 for 4K |
| How long a lost track is kept | BoT-SORT counts it in frames: the team's 90 frames are 3 s at 30 FPS but 6 s at 15 FPS | 3 seconds, converted with the video FPS (90 for palace) |

For palace both rules give the original values (640, 90), so the published results are unchanged (checked row by row). Tested on 9 different videos (vertical phone, rotation metadata, 320×180 at 10 FPS, 60 FPS, 4K, no people, HEVC, VP9, grayscale): all run and produce valid JSON, see `results/video_compatibility.md`. To experiment: `--imgsz 1280`, `--track-buffer-sec 5` (or `yaml` for the YAML value as is), `--conf 0.25`, `--model yolo11s.pt`.

The new parts written for 2.5 are the command itself (`scripts/run_pipeline.py`), a small backend client (`person_detection/backend_client.py`: retries on connection errors and HTTP 5xx, no retry on 4xx, `X-API-Key`, camera registration; standard library only), a general evaluation command (`scripts/evaluate_tracking.py`, MOT or JSONL input) and 13 new tests. The pipeline core (`integrated_tracker.py`, `tracking_json.py`, `tracking_pipeline.py`) is Rana's (Tasks 3.2–3.5) and is used unchanged.

### 5.2 Official results on the original video
All earlier final-pipeline numbers (3.5, 1.4, 1.5) were computed on a compressed 848×464 copy that also starts 3 frames late, so boxes had to be rescaled and frames shifted before comparing with the GT, and Task 1.5 calls its result "an indication, not proof". This run uses the original `palace.mp4` (1280×720, 329 frames), so no rescaling or frame shift is needed, and the exact configuration is recorded in `results/final_pipeline/summary.json`.

| | Value |
|---|---|
| IDF1 | **0.772** |
| MOTA | **0.873** |
| ID switches | 26 |
| Fragmentations | 44 |
| Mostly tracked / mostly lost | 18 / 0 (of 21 people) |
| FP / FN | 91 / 375 (of 3889 GT boxes) |
| Track IDs | 43 for 21 people |
| Lifecycle events | NEW 43, ACTIVE 75, LOST 70, RECOVERED 35, REMOVED 19 |
| Speed | 2.8 FPS end-to-end on a 2-core CPU (GPU speed: Colab) |

Evaluation: `scripts/evaluate_tracking.py` (motmetrics, IoU 0.5, boxes < 80 px removed: the Task 1.3 rules). These numbers are the same as the conf 0.20 row of the 2.4 threshold experiment, as expected: the lifecycle manager and the JSON formatter observe and format the tracks but do not change them. They are **not directly comparable** with 1.4 (0.746) and 1.5 (0.756): those used the compressed copy, a 3-frame shift and their own evaluation code.

### 5.3 Live test with the backend
The pipeline was run against Mohamed Gehad's backend (`backend` branch, `f050ee2`, running locally): **329 of 329 frames accepted**, 0 rejected, and `GET /api/v1/tracking/CAM-PALACE/latest` returned frame 329. With a dashboard-like client subscribed to the WebSocket `/api/v1/ws/tracking/CAM-PALACE`, all 60 frames of a second run arrived live and in order, plus the last stored frame sent on connect (reconnect recovery). Details: `results/final_pipeline/backend_e2e.json`. Observed: a WebSocket client that connects before its camera is registered is closed with code 4404 `unknown_camera`, so the dashboard should register or check the camera first.

### 5.4 Backend contract (schema)
The JSON is validated against `api/tracking.schema.json`, the backend contract (Task 4.1). That file is still only on the `backend` branch, so a copy is kept in `configs/tracking.schema.json` (copied from `f050ee2`). `run_pipeline.py` uses `api/tracking.schema.json` when it exists and the copy otherwise; `summary.json` records which file and its hash. **After the backend is merged into main, delete the copy** so there is one source of truth.

### 5.5 Tracker comparison (input for 1.4 / R-05)
Because the demo shows ID switches when people cross, all six Ultralytics trackers and two ReID models were compared on palace with the same detections: `results/tracker_comparison/README.md`. No tracker beats the team baseline (BoT-SORT, no ReID) on IDF1; the configurations with fewer ID switches track fewer people (e.g. TrackTrack: 10 switches but about a third of the GT boxes missed). `tracker_adapter.py` now also accepts a dedicated ReID model (e.g. `yolo26s-reid.onnx`) for such experiments; the default configuration is unchanged.

## 6. Output format (Task 2.3)

`detections.jsonl`: one line per frame:
```json
{"camera_id": "cam-01", "frame_id": 1, "timestamp_ms": 0.0, "frame_size": [1280, 720],
 "detections": [{"bbox_xywh": [948.5, 219.56, 211.89, 493.2], "confidence": 0.9265, "class_id": 0}],
 "inference_ms": 318.5}
```
`det.txt`: MOT detection format `frame,-1,x,y,w,h,conf,-1,-1,-1` (id = −1, no tracking yet).

## 7. Handoff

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

### For Mohamed Gehad (4.1 / 4.5)
`run_pipeline.py --post <url>` sends every frame to `POST /api/v1/tracking/ingest`, validated against your schema first; tested against your branch (5.3). After the `backend` branch is merged, `configs/tracking.schema.json` can be deleted (5.4).

### For Mohamed Ezzat (6.1 / 6.2 / 6.4)
`python -m pytest tests -q`: 45 tests (video input, detection schema, metrics, detector, tracker adapter, lifecycle states, JSON validation, backend client retries, end-to-end pipeline, adaptive settings). `results/video_compatibility.md` lists the video formats already checked. Tracking metrics for any output: `scripts/evaluate_tracking.py --pred <tracks_mot.txt | tracking.jsonl> --gt <gt.txt>`.

### For Ahmed and Mahmoud (1.4 / 1.5)
`results/final_pipeline/` has the final pipeline output on the original video (no rescaling or frame shift needed), and `results/tracker_comparison/README.md` the comparison of all trackers.

## 8. How to run

```bash
pip install -r requirements.txt

# detection on a video / stream (+ preview video)
python scripts/run_detection.py --source palace.mp4 --out results/run_palace --preview
python scripts/run_detection.py --source rtsp://localhost:8554/cam1 --out results/live --max-frames 300

# 2.5 final pipeline (JSON for the backend), evaluate it, optional live POST to the backend
python scripts/run_pipeline.py --source palace.mp4 --out results/final_pipeline --video
python scripts/evaluate_tracking.py --pred results/final_pipeline/tracks_mot.txt --gt palace/gt/gt.txt
python scripts/run_pipeline.py --source palace.mp4 --out results/run --post http://127.0.0.1:8000 --ensure-camera

# detection + tracking demo video (IDs and trails)
python scripts/run_tracking_demo.py --source palace.mp4 --out results/demo

# 2.1 model selection, 2.4 threshold experiment, 2.4 equivalence check
python scripts/select_model.py --video palace.mp4 --gt palace/gt/gt.txt --out results/model_selection
python scripts/threshold_experiment.py --video palace.mp4 --gt palace/gt/gt.txt --out results/threshold_experiment
python scripts/check_equivalence.py --video palace.mp4 --out results/equivalence

python -m pytest tests -q
```
`gt.txt` is in `../Task_1.2/palace/gt/gt.txt`.

**Colab:** open [`Run_Task_2_Colab.ipynb` in Colab](https://colab.research.google.com/github/HARS-graduation/graduation-project/blob/main/ml/Task_2_Person_Detection/Run_Task_2_Colab.ipynb), select a T4 GPU runtime and run the cells in order. It clones the repo, asks only for `palace.mp4`, runs the tests, the detector and the detection + tracking demo, shows both videos, and can re-run all experiments on the GPU.

## 9. Files

| Path | Content |
|---|---|
| `person_detection/video_source.py` | 2.2 video input & preprocessing |
| `person_detection/detector.py` | 2.1 / 2.3 detector + config |
| `person_detection/schema.py` | Output contract (`Detection`, `FrameDetections`) |
| `person_detection/tracker_adapter.py` | 2.4 detector → BoT-SORT (optional dedicated ReID model) |
| `person_detection/integrated_tracker.py`, `tracking_json.py`, `tracking_pipeline.py` | Rana (3.2–3.5): lifecycle manager, validated JSON, pipeline core |
| `person_detection/backend_client.py` | 2.5 client for the backend ingest API |
| `person_detection/adaptive.py` | 2.5 settings that adapt to each video (input size, lost-track buffer) |
| `person_detection/metrics.py`, `track_metrics.py` | Detection (AP50, P/R/F1) and tracking (motmetrics) evaluation |
| `configs/detector.yaml` | All detector / video settings |
| `configs/tracking.schema.json` | Temporary copy of the backend contract (5.4) |
| `scripts/` | `run_pipeline.py` (2.5), `evaluate_tracking.py`, `run_detection.py`, `run_tracking_demo.py`, `select_model.py`, `threshold_experiment.py`, `check_equivalence.py` |
| `tests/` | 45 tests (`test_person_detection.py`, `test_tracking_pipeline.py`, `test_adaptive.py`) |
| `Run_Task_2_Colab.ipynb` | Run and review everything in Colab (T4) |
| `results/model_selection/` | 2.1 tables and PR curves |
| `results/threshold_experiment/` | 2.4 table + tracks at conf 0.20 |
| `results/equivalence/equivalence.json` | 2.4 verification |
| `results/run_palace/` | Final detections on palace (`detections.jsonl`, `det.txt`, `preview.mp4`, `run_info.json`) |
| `results/final_pipeline/` | 2.5 final pipeline on palace: JSON, MOT tracks, lifecycle events, summary, evaluation, backend test, demo video |
| `results/tracker_comparison/` | All trackers and ReID compared (5.5) |
| `results/video_compatibility.md` | The pipeline on 9 different kinds of video |

## 10. Limitations

- All results use the original `palace.mp4` (1280×720, 329 frames, 5.9 MB, the same file as Task 1.1). An earlier run on a WhatsApp-compressed copy (1024×576) gave the same model ranking but a different best threshold (0.15), see 4.3.
- Task 1.3 ran on JPEG frames extracted from the video with a possibly different Ultralytics version, so our absolute numbers (e.g. IDF1 0.773 at conf 0.25) are **not comparable** with Mahmoud's table (0.735). Only comparisons *within* one table are valid.
- **One short video** (329 frames, 21 people). Differences of a few boxes or one or two switches are weak evidence, as already noted in 1.3.
- **Semi-automatic GT built with YOLO11m**: possible bias in favor of YOLO11m (see §3). The GT also interpolates people through occlusion; no detector can see a fully hidden person, so some FN are unavoidable.
- FPS here was measured on a **2-core CPU without GPU**; GPU speed must be measured in Colab (T4) to compare with 1.3.
- The live-stream path (RTSP) was implemented but tested only with files; it needs a test against MediaMTX once streaming is set up.
- The backend test (5.3) ran on a local copy of the `backend` branch, not on a deployed server, and on CPU, so it shows the contract and the data flow work, not real-time performance.
- ID switches when people cross remain the main weakness (26 on palace). Planned fix: tuning on college footage (WBS 4.3.2, risk R-05).
- Ultralytics is licensed under **AGPL-3.0**; this must be mentioned in the project documentation.
