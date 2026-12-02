# Task 1.2 — Tracking Evaluation Setup (DS-3)
Owner: Ahmed | Date: 2026-11-28 | Depends on: 1.1

## 1. Ground Truth
- **Video:** palace (1280x720, 30 FPS, 329 frames, ~11 s) — see Task 1.1.
- **File:** `palace/gt/gt.txt` in MOT Challenge format: `frame,id,x,y,w,h,conf,class,visibility` (frames start at 1, class=1=person).
- **Statistics:** 3889 boxes | 21 people (one stable ID per person) | mean 11.8 people per frame | box height from 86 to 517 px | no duplicates.

## 2. How it was built
1. **Pre-labeling:** YOLO11m (person only) + BoT-SORT (ReID) → draft boxes + IDs.
2. **Automatic merge** of broken IDs (tracklet stitching by distance and size).
3. **Identity correction by code** (`apply_corrections.py`): we reviewed images of every ID, found where people were swapped by analyzing clothing colors, and grouped the segments that belong to the same person. Examples of swaps that were fixed: ID 4 and ID 9 (a child in a red cap ↔ a woman in a white jacket), and IDs 5, 8, 10 and 16 (each contained more than one person).
4. **Gap filling:** linear interpolation of the boxes for gaps ≤ 45 frames (1.5 s). Longer gaps were left empty (the person is really out of view).
5. Visual review on the video `gt_preview.mp4`.

## 3. Annotation rules
- We label every person with a clearly visible part.
- The box covers the visible part of the person.
- Same person = same ID for the whole video, even after occlusion.
- If a person is occluded for a long time (> 1.5 s) and has no box, that period is left empty.
- Very far people, or people with only very small visible parts, may be left out.

## 4. Metrics and evaluation
| Metric | Meaning |
|---|---|
| **MOTA** | Overall accuracy: 1 − (FP + FN + ID Switches) / number of GT boxes |
| **IDF1** | How stable a person's ID is (the most important identity metric) |
| **ID Switches** | Number of times a person's ID changes |
| **Fragmentations** | Number of times a track is interrupted |
| **MT / ML** | People tracked ≥80% / ≤20% of their time |
| **MOTP** | Position accuracy of the boxes |
| **FP / FN** | Extra boxes / missing boxes |

- **IoU threshold = 0.5** to match a prediction with the GT.
- **Tracker output format:** `frame,id,x,y,w,h,conf,-1,-1,-1` (frames start at 1).
- **Code:** `evaluate.py` (MOTA, ID switches, FP, FN) — standalone, no special libraries needed. The notebook has `motmetrics` for IDF1 and the other official metrics.

## 5. Sanity check
| Test | Result |
|---|---|
| GT against itself | MOTA = 1.0, ID Switches = 0, FP = FN = 0 ✅ |
| Raw pre-label against the GT | MOTA = 0.888, 17 ID switches, 401 FN, 18 FP |

The second test shows the correction really changed the GT compared with the detector output.

## 6. Limitations
- **One short video (329 frames, 21 people):** the numbers are illustrative, not a strong statistical benchmark.
- **Semi-automatic GT:** the boxes come from the detector (they are not drawn by hand), and identity was fixed by code and visual review. There may be small errors (a missing or inaccurate box, or a swap frame that is off by a few frames).
- **People may be missing** without a box (far away or occluded).
- **Possible bias:** the GT was built with YOLO + BoT-SORT, and Task 1.3 also used YOLO11m, so the absolute scores may look better than in a real setup. The tracker most similar to the one used for the GT (`botsort_reid`) did not score best in 1.3, so we found no sign that it is favored.

## 7. Files
`palace/gt/gt.txt`, `palace/seqinfo.ini`, `evaluate.py`, `apply_corrections.py`, `Task_1.2_Tracking_Eval_Setup.ipynb`, `gt_preview.mp4`
