# Task 1.4: Tracking Error Analysis (DS-5)

Owner: Mahmoud | Depends on: 3.2 (Rana), 1.2 (Ahmed) | Feeds: 1.5

## Summary

The final tracker (BoT-SORT without ReID, `track_buffer = 90`) changed the ID of the same person **29 times** for 21 people in the palace video. Most errors are caused by **occlusion and crowding**.

- 17 of the 29 ID switches happened when the person was close to, or overlapping, another person.
- The most common error (17 cases) is: the tracker loses a person, then gives a **new ID** when the person comes back.
- The tracker produced 40 IDs for only 21 people.
- Worst case: the child with the yellow vest and red cap (GT 8) changed ID 7 times between 4 different IDs (3, 9, 74, 90).

## Data and method

| | Ground truth (Task 1.2) | Rana's output (Task 3.5) |
|---|---|---|
| Video | palace, 1280x720, 329 frames | same clip, 848x464, 326 frames |
| Tracker | none | BoT-SORT, no ReID, `track_buffer = 90` |
| Detector | YOLO11m (conf 0.25) | YOLO11m (conf 0.20, no size filter) |

Rana's video is smaller and starts 3 frames later. Before evaluation we:

1. Converted her JSONL boxes (XYXY) to MOT format and scaled them to 1280x720.
2. Added 3 to her frame numbers after matching her frames to the original video. The offset is correct: precision is 98.6% with +3 and 96.0% without it.
3. Evaluated frames 4 to 329 only (3859 GT boxes).

Matching uses IoU = 0.5. A GT person keeps the previous prediction ID while the box still overlaps (standard MOT rule). Sanity test (GT vs GT): IDF1 = 1.0, MOTA = 1.0, ID switches = 0.

## Results

| Metric | Value |
|---|---|
| IDF1 | 0.746 |
| MOTA | 0.835 |
| ID switches | 29 |
| Fragmentations | 46 |
| False negatives (missed GT boxes) | 559 |
| False positives | 47 |
| Tracker IDs vs GT people | 40 vs 21 |

These numbers come from our own code, not motmetrics, so they can differ by a few units. They are close to the Task 1.3 baseline (IDF1 0.735, 31 ID switches), but this is **not an exact comparison**: the detector confidence, size filter and frames are different.

## Error types

### ID switches (29)

| Type | Count | Near another person | Meaning |
|---|---|---|---|
| Lost, then new ID | 17 | 8 | Person lost for a few frames, came back with a new ID |
| Quick reassign | 7 | 5 | ID changed from one frame to the next, no gap |
| Identity transfer | 5 | 4 | Person took an ID that belonged to another person a moment ago |

Example: at frame 117 the child (GT 8) and the person next to him (GT 10) swapped IDs 3 and 9.

### Lost tracks

The tracker missed 559 GT boxes in 56 separate gaps. 17 gaps are 10 frames or longer (416 frames in total).

| Person (GT) | Frames | Length |
|---|---|---|
| 15 | 166 to 217 | 52 |
| 10 | 234 to 278 | 45 |
| 11 | 139 to 176 | 38 |
| 8 | 141 to 172 | 32 |
| 13 | 166 to 197 | 32 |

59% of the missed frames belong to gaps where the person overlapped another person in at least half of the frames.

### Fragmentation

A person's track broke and came back 46 times. The most affected are GT 8 and GT 10 (6 times each), both in the crowded middle of the scene.

## Why it happens

1. **Occlusion and crowding.** Most switches and gaps happen when people overlap.
2. **Similar clothes** (visual observation, not measured). Many examples are between people in similar yellow vests. The tracker does not use appearance, so it cannot tell them apart.
3. **Memory is probably not the problem.** `track_buffer = 90` is enough for almost all gaps (only one gap is 96 frames). The tracker still remembered the person but did not link them back to the same ID.
4. **Detector misses (not separated).** Some of the 559 missed boxes may be people the detector never saw. We did not test the detector alone.

## Recommendations for next steps

These are suggestions from the analysis, not tested fixes. Testing them is the optional task DS-6.

- Try appearance information (a better ReID model or an appearance-based tracker). In Task 1.3 the default ReID was worse (IDF1 0.694), so it is not guaranteed to help.
- Measure the detector alone to find how many misses come from detection, and try a larger image size (Rana used 640).
- Try `match_thresh` and `new_track_thresh` before changing `track_buffer`.
- Tune on more videos (for example MOT17), not only this 11-second clip.

## Limitations

- One short video (11 seconds, 21 people). The numbers show the pattern of errors, not their exact rate.
- The ground truth is semi-automatic and Ahmed left some long gaps without boxes on purpose.
- Rana's output is from a smaller, trimmed copy of the video. We converted it and checked the match, but running her pipeline on the original video would be more exact.
- Analysis code is ours. Error type rules (lost, quick reassign, identity transfer) are our own definitions, not a standard.
- Detector errors and tracker errors are not separated.

## Files

| File | Description |
|---|---|
| `analyze_errors.py` | Analysis script (works on any MOT prediction file) |
| `convert_jsonl_to_mot.py` | Converts Rana's JSONL to MOT format |
| `results/switches.csv` | Every ID switch: frame, person, old and new ID, type |
| `results/miss_runs.csv` | Every gap where a person was missed |
| `results/per_person.csv` | Errors per GT person |
| `results/summary.json` | Main numbers |
| `results/switch_examples.jpg` | Before/after pictures of ID switches |
