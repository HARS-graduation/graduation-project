# Task 1.3: Baseline Tracker Selection and Evaluation (DS-2, DS-4)

Owner: Mahmoud | Depends on: 1.2 (Ahmed) | Feeds: 3.1 (Rana), 1.4, 1.5

## Summary

The chosen baseline is **`botsort_noreid_90`**: BoT-SORT without ReID, `track_buffer = 90`, with YOLO11m and `conf = 0.25`.

Why we chose it:
- It has the fewest ID switches (31).
- It has the best Fragmentations, MT, MOTA and MOTP.
- Its IDF1 (0.735) is only 0.009 below the highest one (`bytetrack_90`, 0.744). We treat a gap under 0.02 as a tie.

## Results

Evaluated with motmetrics at IoU = 0.5 on Ahmed's ground truth (3889 boxes, 21 people, 329 frames). All trackers use the same detector. A box-height filter (boxes shorter than 80 px are removed) is applied to all of them.

| Tracker | IDF1 | ID switches | Frag | MT | MOTA | MOTP | FP | FN | FPS (GPU) |
|---|---|---|---|---|---|---|---|---|---|
| bytetrack_30 | 0.733 | 38 | 79 | 16 | 0.810 | 0.107 | 161 | 539 | 36.6 |
| bytetrack_90 | **0.744** | 37 | 80 | 16 | 0.810 | 0.108 | 161 | 540 | **50.7** |
| **botsort_noreid_90** | 0.735 | **31** | **78** | **17** | **0.814** | **0.079** | 168 | 523 | 30.5 |
| botsort_reid_90 | 0.694 | 37 | 83 | 17 | 0.799 | 0.080 | 231 | 514 | 27.3 |

ML = 0 for all trackers. Full numbers are in `baseline_results.csv`.

## How we chose

1. `botsort_reid_90` is a reference only. The ground truth was built with the same kind of tracker (YOLO11m + BoT-SORT with ReID). It still scored the lowest IDF1, so we see no bias in its favor.
2. The main metric is IDF1, because stable IDs are the goal of the project. A gap under 0.02 counts as a tie.
3. In a tie, we compare ID switches, then Fragmentations, then MT.

## Files

| File | Description |
|---|---|
| `botsort_noreid_90.yaml` | Config of the chosen baseline. **Rana uses this one in 3.1.** |
| `botsort_reid_90.yaml`, `bytetrack_30.yaml`, `bytetrack_90.yaml` | Configs of the other trackers |
| `pred_<tracker>.txt` | Output of each tracker in MOT format: `frame,id,x,y,w,h,conf,-1,-1,-1` (frames start at 1) |
| `baseline_results.csv` | Full results table |
| `README.md` | This file: summary, results and limitations |

## For Rana (3.1)

Run the same tracker with this config:

```python
from ultralytics import YOLO
model = YOLO('yolo11m.pt')
results = model.track(source='img1', tracker='botsort_noreid_90.yaml',
                      classes=[0], conf=0.25, persist=True, stream=True)
```

To check your setup, compare your output with `pred_botsort_noreid_90.txt`. This code has not been tested yet.

## How to run again

1. Open the Task 1.3 notebook in Colab (Runtime, then T4 GPU).
2. Upload `palace.mp4`, `gt.txt` and `evaluate.py` (from Ahmed's Task 1.2 package).
3. Run the cells in order. If motmetrics fails with `np.asfarray`, run this before the evaluation:
   ```python
   import numpy as np
   if not hasattr(np, 'asfarray'):
       np.asfarray = lambda a, dtype=float: np.asarray(a, dtype=dtype)
   ```

## Limitations

- **One short video** (329 frames, about 11 seconds, 21 people). The numbers are for comparing trackers, not a general benchmark. A difference of one or two ID switches is weak evidence.
- **The ground truth is semi-automatic.** The boxes come from YOLO11m. The IDs were fixed with code and a visual check, so small errors are possible.
- **Far-away people are not labeled** in the ground truth (the shortest box is 86 px). We used a size filter (boxes under 80 px removed) for all trackers. We also ran the evaluation without the filter (`MIN_H = 0`): the results were almost the same (FP changed by 1 to 2 boxes per tracker) and the ranking did not change, so the choice does not depend on the filter.
- **Same detector as the ground truth** (YOLO11m). This isolates tracking quality, but the numbers may look better than in a real setup.
- **Absolute scores are not high** (IDF1 about 0.74, 31 to 38 ID switches). A detailed error analysis is in Task 1.4.
- `evaluate.py` counts slightly more ID switches than motmetrics because the two count in different ways. The report uses motmetrics.
