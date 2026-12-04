# Task 1.5 — Final Tracking Performance Evaluation & Limitations Report (DS-7, DS-8)
Owner: Ahmed | Date: 2026-12-02 | Depends on: 1.2 (ground truth), 1.3 (baseline), 3.x (final pipeline), 6.4 (testing)

## 1. Summary

- We evaluated the output of the **final tracking pipeline** (`tracking_output.json`, 326 frames) against the Task 1.2 ground truth at IoU = 0.5.
- **Result:** IDF1 = **0.756**, MOTA = **0.835**, **33 ID switches**, and 40 track IDs for 21 real people.
- Against the baseline chosen in 1.3 (`botsort_noreid_90`) on the same frames: IDF1 is 0.024 higher, MOTA is 0.023 higher, ID switches drop by 3 (36 → 33), and FP drops from 168 to 46. **But** FN rises (523 → 558) and the number of people tracked for at least 80% of their time (MT) falls from 16 to 14.
- **The identity problem is still there:** all 33 ID switches happen after frame 114, and 27 of them after frame 170. Most involve one child (GT ID 8) and groups of people who occlude each other.
- **The gap to the baseline is not conclusive.** It is one short video, the pipeline settings (detector, confidence, tracker config) are not recorded in the output file, and the pipeline ran on an 848x464 copy of the video. Treat the improvement as a hint, not proof.
- **System-level performance (latency) was not measured on the real pipeline.** The 6.4 dashboard tests ran on mock data (see section 5).

## 2. Evaluation method

| Item | Value |
|---|---|
| Ground truth | `gt.txt` from 1.2: 3889 boxes, 21 people, 329 frames (semi-automatic: boxes from YOLO, IDs fixed by code and visual review) |
| Video | palace, 1280x720, 30 FPS |
| Matching | IoU ≥ 0.5 (Hungarian matching per frame) |
| Size filter | Boxes shorter than 80 px are removed (same as 1.3). The pipeline output has no boxes shorter than that anyway |
| Metrics | IDF1/IDP/IDR, MOTA, ID switches, fragmentations, MT/ML, FP/FN |
| Tool | `evaluate_final.py` (standalone, reproduces the numbers) |

**Tool check:** we ran it on Mahmoud's `pred_*.txt` files and got **exactly the same** FP and FN for every tracker, the same IDF1 to three digits (0.735 / 0.744 / 0.733 / 0.694), and the same ID-switch counts as the `sw_evalpy` column (36/41/42/45). So our numbers agree with the `motmetrics` results in 1.3.

### Frame alignment (important)
The pipeline output has **326 frames** and the original video has 329. We compared the boxes to the ground truth with different offsets in 6 segments of the video, and the best offset was **3 frames in every segment**. So pipeline frame k = GT frame k+3, and the first 3 frames of the video are not in the pipeline output. Therefore:
- The boxes were converted from 848x464 to 1280x720 (x and y scaled separately, because the aspect ratio differs slightly), and frame_id was increased by 3.
- Evaluation uses GT frames 4 to 329 (3859 boxes). The baselines were also computed on the same frames so the comparison is fair.

## 3. Results

![Results](fig_results.png)

| System | IDF1 | IDP | IDR | MOTA | ID Sw | Frag* | MT | FP | FN | Pred IDs |
|---|---|---|---|---|---|---|---|---|---|---|
| **Final pipeline** | **0.756** | 0.814 | 0.706 | **0.835** | **33** | 57 | 14 | **46** | 558 | 40 |
| botsort_noreid_90 (baseline) | 0.733 | 0.770 | 0.699 | 0.812 | 36 | 83 | 16 | 168 | 523 | 44 |
| bytetrack_90 | 0.742 | 0.783 | 0.706 | 0.808 | 40 | 83 | 16 | 161 | 539 | 49 |
| bytetrack_30 | 0.731 | 0.771 | 0.696 | 0.808 | 41 | 82 | 16 | 161 | 538 | 50 |
| botsort_reid_90 | 0.692 | 0.719 | 0.667 | 0.796 | 45 | 87 | 17 | 229 | 512 | 59 |

GT = 3859 boxes and 21 people, frames 4-329, ML = 0 for all. Full numbers are in `final_results.csv` (it also has the results on all 329 frames).
\* Fragmentations here use the definition in `evaluate_final.py`. The baseline value (83) differs from the `motmetrics` value in 1.3 (78). Do not compare the two; compare columns inside this table only.

**Reading the numbers:**
- The pipeline is better in precision (far fewer FP: 46 versus 161-229) and in IDF1/MOTA. The main reason is that it outputs fewer boxes (3347 versus 3480-3580).
- It pays for that in recall: FN is higher than the baseline (558 versus 523), so fewer people are tracked completely (MT 14 versus 16).
- The difference in ID switches (33 versus 36) is small and not enough to say identity improved. Using the same logic as 1.3: a difference of one or two ID switches is weak evidence.

## 4. Error analysis (final pipeline)

### 4.1 ID switches (33)
- **Timing:** no switch before frame 114. 6 happen before frame 170, 27 after it, and 21 after frame 218 (right chart in the figure). This is the part of the video with crowding and people crossing in front of each other behind the railing.
- **Most affected people:** GT ID 8 (the child with the red cap and yellow vest) has **10 of the 33**, and flips between pipeline IDs 3, 9, 74, 78 and 90 several times (frames 115-139, then between 74 and 90 every few frames in 271-296). Next: GT ID 10 (woman in a white jacket) 3 times, GT ID 17 (3), GT ID 13 and GT ID 7 (2 each).
- **Pattern:** after a person is occluded, the tracker gives a new ID instead of the old one. In the last part of the video the IDs get very high (ID 117 in the last frame), so the tracker is creating new tracks quickly.

### 4.2 Fragmentation (40 IDs for 21 people)
The pipeline created 40 track IDs for 21 real people. Share of time each person was tracked (matched):
- **Good (≥ 90%):** 9 people, 3 of them tracked 100%.
- **Weak:** GT 13 (man in the green vest) 43%, GT 9 (62%), GT 10 (63%), GT 5 (69%), GT 21 (70%).
This matches the switch pattern: the people who get occluded are the same ones who get lost.

### 4.3 Misses (558 FN)
| Person height in the image | FN count |
|---|---|
| < 120 px (far away) | 38 |
| 120-200 | 246 |
| 200-300 | 220 |
| > 300 (close) | 54 |

- Most FN are **medium-sized people** (120-300 px = 84%), not the very far ones. So the problem is not just "the detector does not see small people".
- 96 FN (17%) are at the image edges (first or last 100 px).
- People with the most FN: GT 10 (110), GT 8 (63), GT 13 (63), GT 5 (54), GT 15 (53). These are the same people with ID switches, so they are probably occluded and the detector does not find them.
- **Note:** the pipeline outputs fewer boxes than the baseline (3347 versus 3504), so there is probably a confidence filter or another setting that removes weak detections. The lowest confidence in the output is 0.202.

*(A deeper error analysis is the work of Task 1.4 (Mahmoud). The above is the minimum needed for this report.)*

## 5. Tracking dashboard tests (6.4)

Source: `tracking-test-cases.pdf` (SV-TRK-TC-001) and `results.json`, run by Mohamed Ezzat on 2 December on build v0.2 and Chrome 157.

| Area | Cases | Pass | Fail |
|---|---|---|---|
| QA-2 Payload / contract | 5 | 5 | 0 |
| QA-3 Track ID consistency | 2 | 0 | 2 |
| QA-4 Occlusion | 2 | 2 | 0 |
| QA-5 Lost tracks | 4 | 1 | 3 |
| QA-6 API & frontend | 8 | 5 | 3 |
| QA-7 Overlay | 5 | 2 | 3 |
| QA-8 End to end | 6 | 4 | 2 |
| QA-9 Performance | 2 | 2 | 0 |
| **Total** | **34** | **21** | **13** |

Visual checks: 5 of 9 passed.

**How to read this:**
- QA-3 and QA-5 were run with **injected faults** in mock data. A failure means the dashboard **does not detect or show** these faults (for example, it shows a track that left the frame as active and still draws stale boxes). It does not mean the real tracker is wrong. These are dashboard defects, not tracking defects.
- The dashboard identity checks **do not compare against real ground truth** (the harness accepts a GT file but none was supplied), and they do not cover our results on palace.
- Examples of frontend defects: the overlay shifts by 42.5 px when the panel is resized (TC-14), filters hide the list but not the boxes (TC-27/28), the timestamp shows the device clock instead of the frame time (TC-18), and the badge stays LIVE when the camera is offline (TC-24).

### Performance (latency / FPS)
| Measurement | Value | Source / note |
|---|---|---|
| Tracker speed (GPU) | 27-51 FPS depending on tracker | Mahmoud's README. The CSV gives slightly different numbers (e.g. bytetrack_30: 36.6 in the README, 45.95 in the CSV), which need clarification |
| API latency | 102 ms | On the **mock adapter**, not a real API |
| Overlay draw (22 boxes) | p95 = 2.22 ms | PDF; one headless run on the build machine |
| Full frame update (24 tracks) | p95 = 14.9 ms (budget 20 ms) | PDF; "preliminary" according to the report's own author |

**Conflict to resolve:** the attached `results.json` (run at 2026-12-02T00:24 UTC) shows the same pass/fail counts (21/13) but very different performance numbers: overlay p95 0.24 ms and full update p95 2.88 ms, and TC-18 shows 00:23:59 versus 23:08:21 in the PDF. These are most likely two different runs. We used the PDF numbers because it is the official document; Mohamed Ezzat must confirm which is correct.

## 6. Limitations

Ordered from most to least serious:

1. **One short video (329 frames ≈ 11 s, 21 people).** Comparisons between trackers with small differences (less than 0.03 IDF1 or 5 ID switches) are not statistically supported. The numbers are for internal comparison, not a general benchmark.
2. **The ground truth is semi-automatic and was built with YOLO11m + BoT-SORT.** The boxes come from the detector, and the IDs were fixed by code and visual review. There may be small errors or missed people. This affects FP/FN (any person not in the GT counts as an FP). `botsort_reid` (the same kind of tracker used for the GT) scored the lowest, so there is no evidence of bias in its favor.
3. **The settings of the final pipeline are unknown.** The file has no tracker name, detector, confidence or config, and `global_id` is null on every box. We assumed it is the final pipeline output (3.5) from Rana. We cannot say whether the gain over the baseline comes from the tracker itself or from a different detector, threshold or resolution.
4. **The pipeline ran at 848x464, not 1280x720**, and is converted to the GT scale with different factors for x and y. Box accuracy (and therefore matching at IoU 0.5) may be slightly affected. The pipeline output also lacks the first 3 frames (removed from the evaluation).
5. **Real latency and end-to-end performance were not measured.** The dashboard tests ran on a mock feed, HTTP mode was not run (no service deployed), performance numbers come from one run on Chrome only (not Firefox/Safari), and the PDF and `results.json` disagree. There is no measurement of the real pipeline time (detection + tracking + JSON + API + UI).
6. **Occlusion and ID switches are still an open problem.** Even our best result (IDF1 0.756) has 33 switches and 40 IDs for 21 people.
7. **Single camera.** Multi-camera Re-ID is outside the Core (`global_id` = null).
8. **The 80 px filter:** very far people are not evaluated.
9. **The definitions of fragmentation and ID switch** differ between `motmetrics` and our tool (3-5 in ID switches and a larger difference in fragmentations). Compare only with the same tool.

## 7. Recommendations

1. **Rana:** record the final pipeline config (detector, conf, imgsz, tracker yaml) in the output or the README, and run the baseline on the same 848x464 copy so the comparison is fair.
2. **Improve occlusion handling:** try a larger `track_buffer`, ReID settings or better lost-track management, because most switches happen after occlusion (GT 8, 10 and 13).
3. **Measure real latency:** Mohamed Ezzat should run HTTP mode against a real service with the real pipeline, resolve the PDF versus `results.json` conflict, and measure end-to-end time per frame.
4. **Widen the evaluation:** add 1-2 MOT17 sequences (static camera, ready ground truth) to make the numbers stronger.
5. **Dashboard fixes** (from the QA report): fix the 13 defects before the final demo, in this order: lost-track state, filters, and the overlay in letterbox mode.

## 8. Files
`Task_1.5_Final_Tracking_Evaluation_Report.md` (this report), `fig_results.png`, `final_results.csv` (all numbers), `evaluate_final.py` (evaluation), `gt.txt`.

**Re-run:** `python evaluate_final.py gt.txt tracking_output.json 3 80`
