# Task F1.4 - Fight Evaluation Setup (v2)

Measures how good a fight detector is. It does not detect fights itself.
It follows the approved F1.1 definition: labels `fight` / `non_fight` / `uncertain`, a +-2 s tolerance for events, and the targets in F1.1 section 6.
`uncertain` clips are left out of every number.

## Files
| File | What it is |
|---|---|
| `evaluate_fight.py` | The script (Python standard library only) |
| `test_evaluate.py` | Tests with numbers calculated by hand. Run it to check the script |
| `demo_*.csv` | Small fake examples that show the file formats |

## Mode 1: clip (RWF-2000, one score per 5 s clip)
```
python evaluate_fight.py --mode clip clips_rwf_split_val.csv clip_preds.csv --out results/
```
- Labels: the clips CSV from F1.3 (needs `clip_id`, `label`; `negative_subtype` is used if filled).
- Predictions `clip_preds.csv`: `clip_id,score` (score 0 to 1, higher = more likely a fight). One row for every labelled clip.
- Output: precision, recall, F1, accuracy, false positive rate, ROC-AUC, false positives per non-fight subtype, and a threshold table.
- It also prints the threshold with the lowest false-positive rate that still keeps recall at 80% or more.

## Mode 2: event (long videos with fight intervals)
```
python evaluate_fight.py --mode event labels.csv preds.csv --out results/
```
- Labels: `video,start_sec,end_sec,label` covering the whole video.
- Predictions: `video,start_sec,end_sec,score`.
- Output: precision, recall, F1, false alarms per hour, detection delay, and PASS/FAIL against the F1.1 targets.
- Options: `--threshold` (default 0.5), `--tolerance` (default 2 s), `--min-overlap` (default 0.5 s).

## Output files (both modes)
`summary.json` (main numbers), `sweep.csv` (threshold table), `errors.csv` (every missed fight and false alarm; use it for F1.6).

## How events are counted
- A prediction is **correct** if it overlaps a real fight (widened by the tolerance) by at least 0.5 s.
- A fight is **detected** if at least one correct prediction touches it, otherwise **missed**.
- A prediction that matches no fight is a **false alarm**, unless it overlaps an `uncertain` part. Then it is ignored.
- **Delay** = start of the first correct prediction minus the real fight start, for detected fights only.

## Important
- Pick the threshold on the validation set, then report test numbers at that same threshold.
- With RWF-2000 only (no test set yet), every number is a **validation** number. Say so in the report.
- RWF-2000 non-fight clips are mostly quiet scenes, so false positives will look better here than on real cameras (see F1.2).
- Demo numbers are fake. They only prove the script works.

## Checked on the real F1.3 files (Ahmed, RWF-2000)
Run on 2026-12-09 with `clips_rwf_split_train.csv` and `clips_rwf_split_val.csv`.

| Check | Result |
|---|---|
| Columns | `clip_id`, `label`, `negative_subtype`, `group_id` are present. The script reads the file as it is |
| Train clips | 1,281 (641 fight, 640 non-fight) |
| Val clips | 322 (162 fight, 160 non-fight), no `uncertain` clips |
| Counts vs. F1.3 report | Same numbers |
| Leakage | No `group_id` appears in both train and val |
| Random scores on val | Accuracy 0.447, ROC-AUC 0.450 (expected for random) |
| Perfect scores on val | Every metric 1.000 |

What this proves: the script reads Ahmed's files and counts correctly. It does **not** say anything about a real model, because no model has been run yet.

Open points from Ahmed's files:
- `negative_subtype` is empty in all 1,603 clips, so the "false positives by subtype" table stays empty until the hard-negative clips are tagged by hand.
- The files cover 1,603 of the 2,000 RWF-2000 clips (397 were not extracted). Numbers change if the full set is used.
- There is no test set yet. CCTV-Fights is waiting for approval and UCF-Crime is not downloaded. So all numbers for now are **validation** numbers, and event mode has not been run on real long videos.
