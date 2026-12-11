# Campus Fight Data Plan (test set, hard negatives, false alarms per hour)

Owner: Rahaf (risk owner of R-01 and R-02 in T-06) | Status: **Draft for the team and the supervisor** | Feeds: F1.3 (test split), F1.4 (event mode), F1.5, F2.4, F6.2, F1.7

## 1. Why this is needed

| Problem | Effect | What this plan collects |
|---|---|---|
| No test set from real cameras (F1.3: test split empty; CCTV-Fights waiting for approval) | RWF-2000 numbers are validation numbers on YouTube clips; they do not show how the model works on college cameras (R-01) | **Set A + B**: staged fights and hard negatives on the college cameras |
| RWF-2000 non-fight clips are mostly quiet scenes (906 of 1,000 `normal`; 3 `sport`, 4 `hug`, 5 `play`) | The model has hardly seen students playing, hugging or pushing in a crowd → false alarms (R-01) | **Set B**: hard negatives, same people and places as the fights |
| Fights in crowds are partly hidden (R-02) | Missed fights | Occlusion variants in Set A |
| F1.1 target "≤ 1 false alarm per camera-hour" cannot be measured on 5 s clips | Nobody can say whether the system is usable | **Set C**: hours of ordinary campus footage |
| High, wide cameras: people are small (F2.2 ROI option) | Full-frame vs person-ROI must be compared on real camera geometry (F1.5) | Distance and frame-position variants in Set A |

**Rule: all campus data is test data.** It is never used for training or threshold selection until the team decides otherwise (then split by recording day, never the same day in both).

## 2. Permissions (start first: they take the longest)

1. Letter signed by the supervisor (د. محمد السيد جاد) to the college administration: purpose, cameras, dates, who has access, retention.
2. Written consent of every actor in Sets A and B (they are filmed doing staged fights).
3. Set C (ordinary footage): the administration decides; faces are never published, the footage stays off the repo and inside the team (F1.1 §8), and only labels/CSV files are committed.
4. The same letter can include the request to sign the **NTU CCTV-Fights** form (Ahmed's F1.2 open item).

## 3. What to record

Cameras: the 4–6 pilot cameras of the proposal, at their normal position, resolution and frame rate (do not move or zoom them for the recording: the test must match the real setup). If the system will read the cameras through MediaMTX, record through the same path.

### Set A — staged fights (safety first)
Actors: team members or volunteers. **No real hits**: pulled punches, slow-motion rehearsal first, a mat for take-downs, a team member watching for safety, stop at any sign of pain.

| Variant | Values | Why |
|---|---|---|
| Type | push/shove, punches (pulled), kicks, grappling, take-down, 2 vs 1, group (4+) | F1.1 §2 fight types |
| Distance to camera | near, middle, **far** | small people (F2.2 ROI vs full frame) |
| Position in the frame | centre, **edge** | the centre crop drops about half of a 16:9 frame |
| Occlusion | open area, partly behind people/objects, inside a crowd | R-02 |
| Light | day, evening/indoor | domain gap |
| Length | 5–20 s of fighting, with 10 s of normal activity before and after | detection delay (F1.4) needs a clear start |

Target: **≥ 60 fight events** (e.g. 5 scenarios × 4 cameras × 3 repeats), spread over the variants.

### Set B — hard negatives (same people, same places, same day)

| F1.1 subtype | What to stage |
|---|---|
| `hug` | greeting hugs, carrying a friend on the back |
| `play` | play-fighting **while laughing**, tickling, friendly pushing |
| `sport` | football / basketball on campus, a few seconds of shadow boxing |
| `dance` | jumping together, celebrating |
| `crowd` | dense group at a gate or a queue, bumping, people running |
| `fall_or_accident` | someone trips, is bumped by accident |

Target: **≥ 60 events**, about the same count as Set A, recorded right after the fights with the same actors and clothes (so clothes, place and camera cannot tell the classes apart: the same shortcut idea as F2.2).

### Set C — ordinary footage (false alarms per hour)
Continuous recording of normal campus life on every pilot camera, different days and times (morning rush, breaks, empty hours). Nobody is told to do anything.

How many hours: with **0** false alarms in *T* camera-hours, the 95 % upper bound on the false-alarm rate is about **3 / T** per hour ("rule of three"). So:

| Camera-hours | False alarms seen | We can claim (95 %) |
|---|---|---|
| 10 | 0 | ≤ 0.3 per hour |
| 10 | 3 | 0.3 per hour measured, upper bound ≈ 0.78 |
| 3 | 0 | ≤ 1 per hour (just meets the F1.1 target) |

Target: **≥ 10 camera-hours** (e.g. 5 cameras × 2 h). More is better and costs only storage.

## 4. Labels (format already used by the team)

- One row per event, per video: `video,start_sec,end_sec,label` (F1.4 event mode), label `fight` / `non_fight` / `uncertain`, plus `negative_subtype`, `camera_id`, `distance` (near/mid/far), `frame_position` (centre/edge), `occlusion` (none/partial/crowd), `light`.
- Set C: one row covering the whole video as `non_fight`, with any real incident marked if it happens.
- Two reviewers label Sets A and B separately; disagreement → `uncertain` (F1.1 §2).
- Ahmed's `tools/fight_data.py intervals` and `cut` turn these rows into 5 s clips and the test split (`--holdout-dataset campus`).

## 5. What the team will be able to report

| Question | Metric (F1.4) | Data |
|---|---|---|
| Does it detect real fights on our cameras? | event recall, precision, detection delay | A |
| Which hard negatives fool it? | false positives per subtype | B |
| Is it usable for an operator? | false alarms per camera-hour (with the bound above) | C |
| Full frame or person ROI? (F1.5) | recall by distance and by frame position, for both inputs | A + B |
| Which threshold for low / medium / high sensitivity (F1.1 §5)? | recall vs false alarms per hour | A + B + C |

## 6. Plan

| Step | Who | When |
|---|---|---|
| Letter + consent forms + CCTV-Fights form to the supervisor | Rahaf | this week |
| Scenario list and safety rules agreed, actors found | Rahaf + Ahmed | after approval |
| Recording day: Sets A + B (about half a day with 4–6 cameras) | team | first free day after approval |
| Set C: recordings collected during a normal week | M. Gehad (streaming / storage) | same week |
| Labels by two reviewers | Ahmed + Mahmoud | the week after |
| Campus test split + first evaluation | Mahmoud (F1.4) / Rahaf (F2.4) | when the model exists |

## 7. Open points for the supervisor
1. Are staged fights on campus allowed, and where (a room with a camera, or outdoors)?
2. May ordinary footage be recorded for Set C, and for how long may it be kept?
3. Is "≤ 1 false alarm per camera-hour" the right target for the operators who will use the system?
