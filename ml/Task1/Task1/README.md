# Data Science — Ahmed's Tasks (1.1, 1.2, 1.5)

Owner: Ahmed | Group: Data Science | Feeds: 1.3 (Mahmoud), 1.4, 6.x

| Task | IDs | What it is | Status |
|---|---|---|---|
| **1.1** Dataset Selection & Data Inspection | DS-1 | Choose and inspect the video we evaluate on | Done |
| **1.2** Tracking Evaluation Setup | DS-3 | Build the ground truth and the MOT evaluation | Done |
| **1.5** Final Tracking Performance Evaluation & Limitations Report | DS-7, DS-8 | Evaluate the final pipeline and write the limitations | Done (see "Open items") |

## Folder layout

```
task1.1/   Task_1.1_Dataset_Selection.md, inspect_video.py, video_info.json, sample_frames.jpg
task1.2/   palace/gt/gt.txt, palace/seqinfo.ini, evaluate.py, apply_corrections.py,
           Task_1.2_Tracking_Eval_Setup.ipynb, Task_1.2_Tracking_Evaluation_Setup.md, gt_preview.mp4
task1.5/   Task_1.5_Final_Tracking_Evaluation_Report.md, fig_results.png, final_results.csv,
           evaluate_final.py, gt.txt, tracking_output.json (Rana's final pipeline output)
```

The video itself (`palace.mp4`) is not in the repo. Put it next to the scripts when you re-run anything.

## 1.1 — Dataset
- Video: **palace** — 1280x720, 30 FPS, 329 frames (~11 s), handheld camera with slight drift.
- 10-20 people per frame, with real occlusions and similar-looking clothes, so it stresses ID stability.
- Limit: one short video. Numbers are for comparing our trackers, not a general benchmark.
- Re-run: `python inspect_video.py palace.mp4 out/`

## 1.2 — Ground truth and evaluation
- **`task1.2/palace/gt/gt.txt`** is the ground truth in MOT format (`frame,id,x,y,w,h,conf,class,visibility`, frames start at 1): **3889 boxes, 21 people, 329 frames**.
- How it was built: YOLO11m + BoT-SORT draft, tracklet stitching, then **ID fixes by code and visual review** (`apply_corrections.py` has every rule). The boxes come from the detector, so small errors are possible. Gaps up to 45 frames are interpolated.
- Metrics: IDF1, MOTA, ID switches, Fragmentations, MT/ML, FP/FN at **IoU = 0.5**.
- `evaluate.py` gives MOTA, ID switches, FP, FN. The notebook uses `motmetrics` for the official IDF1.
- Sanity check: the GT against itself gives MOTA 1.0 and 0 ID switches.
- The notebook is the first setup (draft labels). The final GT comes from `apply_corrections.py`.

## 1.5 — Final evaluation (summary)
Evaluated Rana's `tracking_output.json` against the GT (GT frames 4-329; the pipeline output lacks the first 3 frames, measured in 6 video segments).

| System | IDF1 | MOTA | ID Sw | FP | FN | Pred IDs |
|---|---|---|---|---|---|---|
| **Final pipeline** | **0.756** | **0.835** | **33** | 46 | 558 | 40 |
| botsort_noreid_90 (baseline, 1.3) | 0.733 | 0.812 | 36 | 168 | 523 | 44 |

- Better precision and IDF1 than the baseline, but more misses (FN, MT 14 vs 16).
- ID problems remain: 40 IDs for 21 people. All 33 switches happen after frame 114, mostly around people who get occluded (one child accounts for 10).
- The gap to the baseline is small and comes from one short video, so treat it as a hint, not proof.
- Full report, error analysis and limitations: `task1.5/Task_1.5_Final_Tracking_Evaluation_Report.md`
- Re-run (from `task1.5/`): `python evaluate_final.py gt.txt tracking_output.json 3 80` (needs `numpy`, `pandas`, `scipy`)

Our evaluator was checked against Mahmoud's Task 1.3 numbers: same FP and FN, same IDF1 to three digits.

## Open items
1. **Video source and license** are not written yet (Task 1.1 doc has a TODO).
2. **Final pipeline config** (detector, conf, image size, tracker yaml) is not recorded in `tracking_output.json`. Rana should add it. Until then we cannot say if the gain over the baseline comes from the tracker or from other settings.
3. **No real end-to-end latency.** The dashboard tests (6.4) ran on a mock feed. Also, `tracking-test-cases.pdf` and `results.json` disagree on performance numbers (e.g. full-frame update p95: 14.9 ms vs 2.88 ms). Mohamed Ezzat should confirm.
4. **FPS numbers in Mahmoud's README and CSV differ** (e.g. bytetrack_30: 36.6 vs 45.95).
5. Task 1.4 (error analysis) is Mahmoud's. Section 4 of the 1.5 report has a short version only.

## Known limits
One 11-second video, a semi-automatic ground truth, single camera, and boxes shorter than 80 px are not evaluated.
