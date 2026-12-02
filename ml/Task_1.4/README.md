# Task 1.4: Tracking Error Analysis (DS-5)

Owner: Mahmoud | Depends on: 3.2 (Rana), 1.2 (Ahmed) | Feeds: 1.5

This folder explains **where and why** our tracker changes a person's ID. Full report: `Task_1.4_Tracking_Error_Analysis.md`.

## Summary

The final tracker (BoT-SORT, no ReID, `track_buffer = 90`) changed the ID of the same person **29 times** for 21 people in the palace video.

- Most errors come from **occlusion and crowding**: 17 of 29 ID switches happened near another person.
- The most common error (17 cases): the tracker loses a person, then gives a **new ID** when they return.
- The tracker used 40 IDs for 21 people.
- Worst case: one child (GT 8) changed ID 7 times.

| Metric | Value |
|---|---|
| IDF1 | 0.746 |
| MOTA | 0.835 |
| ID switches | 29 |
| Fragmentations | 46 |
| Missed GT boxes (FN) | 559 |
| Extra boxes (FP) | 47 |

These numbers are close to the Task 1.3 baseline (IDF1 0.735, 31 ID switches), but the two runs are **not an exact comparison**: the detector confidence (0.20 vs 0.25), the size filter and the frames are different.

## Input

- Ground truth: `gt.txt` from Ahmed (Task 1.2), 1280x720, 329 frames.
- Tracker output: Rana's `final_tracking_output.jsonl` (Task 3.5), 848x464, 326 frames. Her video starts 3 frames later than the original, so we scale the boxes and add 3 to the frame numbers.

## How to run

```bash
# 1) Convert Rana's JSONL to MOT format (x scale = 1280/848, y scale = 720/464, frame offset = 3)
python convert_jsonl_to_mot.py final_tracking_output.jsonl pred.txt 1.5094 1.5517 3

# 2) Analyze frames 4 to 329 (the first 3 GT frames have no prediction)
python analyze_errors.py gt.txt pred.txt results --min-frame 4 --frames-dir img1
```

If you run the tracker on the original video (329 frames, 1280x720), skip step 1 and run step 2 without `--min-frame`.

Requirements: Python 3, numpy, pandas, scipy, opencv-python (opencv is only needed for the example pictures).

Sanity test: running the script with the GT as both inputs gives IDF1 = 1.0, MOTA = 1.0 and 0 ID switches.

## Files

| File | Description |
|---|---|
| `Task_1.4_Tracking_Error_Analysis.md` | Full report |
| `analyze_errors.py` | Analysis script (works on any MOT prediction file) |
| `convert_jsonl_to_mot.py` | Converts Rana's JSONL to MOT format |
| `results/switches.csv` | Every ID switch: frame, person, old and new ID, type |
| `results/miss_runs.csv` | Every gap where a person was missed |
| `results/per_person.csv` | Errors per GT person |
| `results/summary.json` | Main numbers |
| `results/switch_examples.jpg` | Before and after pictures of ID switches |

## Limitations

- One short video (11 seconds, 21 people): the numbers show the pattern of errors, not their exact rate.
- The ground truth is semi-automatic, with some long gaps left without boxes on purpose.
- Rana's output comes from a smaller copy of the video. We converted and checked it (precision 98.6%), but running her pipeline on the original video would be more exact.
- The analysis is our own code, not motmetrics, so numbers can differ by a few units. The error types (lost, quick reassign, identity transfer) are our own definitions.
- Detector misses and tracker errors are not separated.

## Next steps (optional, DS-6)

Try appearance information (a better ReID model), measure the detector alone, tune `match_thresh` and `new_track_thresh`, and test on more videos. None of these are tested yet.
