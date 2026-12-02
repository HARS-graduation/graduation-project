# Tracker comparison on palace (input for Task 1.4 / R-05)

**Date:** 2026-12-02 | **Run by:** Rahaf (Task 2 pipeline) | **Status:** exploratory, not a decision

## Setup
- Video: original `palace.mp4` (1280×720, 329 frames, 21 people), GT from Task 1.2.
- Detector: YOLO11m, conf 0.20, NMS IoU 0.5, imgsz 640 (same detections for every tracker).
- Trackers: Ultralytics 8.4.224 implementations, fed through `person_detection/tracker_adapter.py`.
- Evaluation: motmetrics, IoU 0.5, boxes < 80 px removed (Task 1.3 rules).
- `track_buffer` = 90 for all (same as the team baseline).

## 1. All trackers (default settings)

| Tracker | IDF1 | ID sw | Frag | MT | MOTA | FP | FN | IDs |
|---|---|---|---|---|---|---|---|---|
| **BoT-SORT, no ReID (team baseline)** | **0.772** | 26 | 44 | 18 | 0.873 | 91 | 375 | 43 |
| OC-SORT | 0.764 | 31 | 55 | 19 | 0.873 | 73 | 391 | 39 |
| OC-SORT + byte | 0.761 | 31 | 48 | 19 | 0.873 | 94 | 367 | 39 |
| FastTrack (occlusion-aware) | 0.749 | 28 | 45 | 19 | 0.871 | 100 | 374 | 42 |
| Deep OC-SORT + ReID (yolo26m-reid) | 0.755 | **25** | 44 | 19 | **0.876** | 89 | 367 | 37 |
| TrackTrack | 0.754 | **10** | 31 | 9 | 0.744 | 1 | 985 | 25 |

## 2. ReID added to BoT-SORT

| | IDF1 | ID sw | Frag | MT | FP | FN | IDs |
|---|---|---|---|---|---|---|---|
| No ReID (baseline) | 0.772 | **26** | 44 | 18 | 91 | 375 | 43 |
| ReID yolo26s-reid | 0.759 | 31 | 46 | 20 | 145 | 345 | 50 |
| ReID yolo26m-reid | 0.775 | 35 | 45 | 20 | 147 | 342 | 48 |

## 3. TrackTrack: lowering its thresholds

| high / new / low thresh | lost_match_thr | IDF1 | ID sw | MT | MOTA | FN |
|---|---|---|---|---|---|---|
| 0.60 / 0.70 / 0.25 (default) | 0 | 0.754 | **10** | 9 | 0.744 | 985 |
| 0.45 / 0.55 / 0.20 | 0 | 0.736 | 17 | 13 | 0.815 | 672 |
| 0.35 / 0.45 / 0.20 | 0 | 0.734 | 20 | 14 | 0.850 | 528 |
| 0.35 / 0.45 / 0.20 | 0.9 | 0.748 | 18 | 16 | 0.855 | 499 |
| 0.25 / 0.35 / 0.20 | 0.9 | 0.743 | 22 | 18 | 0.870 | 360 |
| 0.25 / 0.35 / 0.20 | 0 | 0.719 | 27 | 17 | 0.872 | 385 |

## Findings
1. **No tracker beats the team baseline (BoT-SORT, no ReID) on IDF1**, the main metric chosen in Task 1.3.
2. **Fewer ID switches only come with fewer people tracked.** TrackTrack reaches 10 switches because it does not track about a third of the GT boxes (FN 985, mostly-tracked 9 of 21). As its thresholds are lowered to track everyone again, the switches return (27). A person who is not tracked cannot be switched.
3. **ReID does not help on this video.** Many people wear the same yellow tour vest, so appearance does not separate them.
4. Deep OC-SORT + ReID is the only option with slightly fewer switches (25) and the best MOTA, at lower IDF1 (0.755) and about 50× the tracking time on CPU.

## Limits
- One short public video. Settings that look best here may not transfer to campus cameras (overfitting); this is why WBS 4.3.2 tunes on college sequences.
- Tracker internals and defaults depend on the Ultralytics version (pinned 8.4.224).

## Suggested next steps (team decision)
- Task 1.4: locate the frames where switches happen and classify the cause (crossing, long occlusion, similar appearance, frame edge).
- Keep BoT-SORT for now (R-05 contingency: accept and document).
- Re-run this comparison on a second video (e.g. MOT17-04) and, later, on college footage before changing the tracker.
