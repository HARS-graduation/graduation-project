# F2 — Fight Detection Model (F2.1 – F2.4)

**Owner:** Rahaf | **Depends on:** F1.1, F1.3 (Ahmed), F1.4, F1.5 (Mahmoud) | **Feeds:** F3.2, F3.4 (Rana), F1.6 (Mahmoud), F6.2

| Task | Status |
|---|---|
| **F2.1 Fight Model Setup** | **Done**: r2plus1d_18 (Kinetics-400), preset checked against the weights, 13.9 ms per clip on a T4 |
| **F2.2 Video Clip Input & Frame / Pose Preparation** | **Done (code + 75 tests): full-frame input and person-centred ROI input; resolution, black-border, brightness and sharpness shortcuts handled. Real-data run: notebook ready (`Run_F2_2_Colab.ipynb`), results to be added** |
| **F2.3 Fight Classifier & Fight Score Output** | **Done**: one-logit head, `scripts/predict.py` (F1.4 clip and event formats) |
| **F2.4 Training / Fine-tuning & Threshold Selection** | **Done**: val ROC-AUC **0.949**, threshold 0.70 → recall 0.815, FPR 0.085 (RWF-2000 val, 2026-12-12) |

> The dependency table lists F2.2 as depending on "F2.1, 2.2" (itself). The real dependency is F2.1 for the final preset only; everything else in F2.2 does not depend on the model and was done first.

---

## F2.1 / F2.3 / F2.4 — Model, fight score, training and threshold

**Why this approach.** F1.5 (Mahmoud) compared hand-made features only: motion features + gradient boosting reach val AUC **0.855** (and 0.858 on 240 px copies, so motion is real signal), while quality "meta" features alone reach 0.78 (the shortcut F2.2 removes). The video model and pose rows of F1.5 were not run. A pretrained video network learns motion directly from the frames, so F2 starts from one and must beat **0.855** on the same validation set to justify itself.

**F2.1 setup (`fight_model/model.py`).** torchvision Kinetics-400 backbones, so Colab needs nothing beyond torch / torchvision:

| backbone | params | input preset | note |
|---|---|---|---|
| **`r2plus1d_18`** (default) | 31.3 M | `r2plus1d_18`: 16 frames, 128 → 112 | light, fast on a T4 |
| `r3d_18` / `mc3_18` | 33.2 M / 11.5 M | same | alternatives of the same family |
| `mvit_v2_s` | 34.2 M | `mvit_v2_s`: 16 frames, 256 → 224 | transformer, slower, needs batch 8 |

The original head is replaced by dropout + one linear output (one logit per clip). `scripts/setup_check.py` loads the weights, compares what they expect (crop, mean, std) with the F2.2 preset, runs real cached clips and measures milliseconds per clip at batch 1 (live camera) and batch 8.

**F2.3 fight score.** `fight_score = sigmoid(logit)` in 0..1; with several views (3 crops at evaluation) the view scores are averaged. `scripts/predict.py` writes exactly the F1.4 formats: `clip_id,score` for clips, `video,start_sec,end_sec,score` for 5 s windows every 1 s on long videos (`--tracks tracking.jsonl` scores each group of close people instead and adds their `track_ids`, the field F3.1 / F3.3 need).

**F2.4 training (`scripts/train.py`).**
- input: the F2.2 cache (`clips_cached.csv`), train split for training, val for model selection;
- epoch 0 trains only the new head, then all layers: AdamW (backbone 1e-4, head 1e-3), cosine decay, mixed precision, gradient clipping;
- best epoch = highest val AUC (lower val loss on a tie); early stop after 4 epochs without improvement;
- checkpoints on Drive every epoch (`--resume` after a Colab disconnect);
- final val scores with 3 crops; threshold = **lowest FPR with recall ≥ 0.80 on the F1.4 grid 0.05…0.95**, the same rule and grid as `evaluate_fight.py` (checked: both give the same threshold), then F1.4's script is run on the predictions (`--f14-script`);
- report: AUC, metrics at 0.5 and at the threshold, and **AUC inside source-resolution groups** (≤240, 241–480, >480 px) as in F1.5: a model that learned resolution would fall to ~0.5 inside each group.

**Tested (CPU, random weights, synthetic clips where "fight" = fast jerky motion, "non-fight" = slow walk, resolutions mixed in both classes):** the network learns it (val AUC 1.0 within 2 epochs, also 1.0 inside each resolution group); the threshold equals F1.4's; resume continues from the last epoch; both predict modes write F1.4-format files; `setup_check.py` runs. These tests check the code, not fight detection: real numbers come from the Colab run.

### Result on RWF-2000 (Colab T4, 2026-12-12, `results/f2_model_r2plus1d_18/`)

**F2.1 setup check:** `R2Plus1D_18_Weights.KINETICS400_V1` (Kinetics-400 top-1 67.5 %), 31.3 M parameters; crop and mean/std of the `r2plus1d_18` preset match the weights; scores in 0..1, no NaN; **13.9 ms per 5 s clip** (batch 1), 10.7 ms (batch 8). The fight model alone could serve ~70 cameras at one window per second; clip loading (1.1 s per clip from Drive here) and detection + tracking, not the fight model, set the real limit (to be measured in F3.4 on the demo machine).

**F2.4 training:** 6 epochs (early stop), best epoch 1; ~5 min per epoch (the first 17 min while Drive warmed up).

| epoch | train loss | val AUC | val loss |
|---|---|---|---|
| 0 (head only) | 0.694 | 0.856 | 0.592 |
| **1** | 0.424 | **0.938** | **0.419** |
| 2 | 0.316 | 0.920 | 0.613 |
| 3 | 0.279 | 0.925 | 0.457 |
| 4 | 0.233 | 0.922 | 0.549 |
| 5 | 0.197 | 0.931 | 0.497 |

Train loss keeps falling while val AUC stays ~0.92–0.93 after epoch 1: the model starts to fit the 1,576 training clips. Best epoch 1 is used.

**Final evaluation (best epoch, 3 crops, F1.4 `evaluate_fight.py`):**

| | value |
|---|---|
| **val ROC-AUC** | **0.949** (F1.5 baseline: 0.855) |
| threshold (lowest FPR with recall ≥ 0.80) | **0.70** |
| at 0.70: precision / recall / FPR | 0.906 / 0.815 / 0.085 (TP 163, FP 17, FN 37, TN 183) |
| at 0.50: precision / recall / FPR | 0.856 / 0.895 / 0.150 |

Other points of the same curve, useful for the sensitivity levels of F1.1 §5:

| threshold | recall | FPR | precision |
|---|---|---|---|
| 0.45 | 0.940 | 0.175 | 0.843 |
| 0.60 | 0.870 | 0.135 | 0.866 |
| **0.70** | **0.815** | **0.085** | **0.906** |
| 0.75 | 0.725 | 0.055 | 0.929 |

The threshold sits at the edge of the recall rule: at 0.75 recall already falls to 0.725.

**No resolution shortcut (H3):** AUC inside each source-resolution group stays high: ≤240 px **0.959** (137 clips), 241–480 px **0.922** (99), >480 px **0.894** (164). A model that had learned resolution would be near 0.5 inside each group.

**False alarms by F1.1 subtype (threshold 0.70):** play 2 / 4, crowd 3 / 13, normal 12 / 179 (6.7 %), fall 0 / 2, hug 0 / 1, sport 0 / 1. Play-fighting and crowds fool the model most, as expected (R-01); some false alarms score above 0.99. The counts of hard negatives are far too small for rates; the campus Set B is what can measure them.

**PoC hypotheses:** H1 (AUC > 0.855) **met: 0.949**. H2 (recall ≥ 0.80) **met: 0.815 at FPR 0.085**. H3 (no quality shortcut) **met** at the input (F2.2) and at the output (AUC by resolution). H4 (fight model fast enough) **met for the model** (13.9 ms per clip); end-to-end latency with detection + tracking still to be measured.

**Honest limits.** Best epoch and threshold were both chosen on RWF-2000 val, and the numbers are reported on the same val: they are optimistic. The threshold is chosen on RWF-2000 val, the same clips it is reported on, and with the F1.4 rule it sits right at the recall-0.80 edge: on new cameras recall can fall below 0.80. Until a test set exists (campus plan, CCTV-Fights), every number is a validation number.

## F2.2 — Video Clip Input & Frame / Pose Preparation

### 1. Summary of decisions

| Decision | Value | Why (details below) |
|---|---|---|
| Resolution policy | **every frame → short side 240 px first**, then model size | Removes the resolution shortcut found by Ahmed (val: fight median 720 px, non-fight 240 px) |
| Black bars | **cut** before anything else (static dark, flat rows/columns in every sampled frame; dark night scenes kept) | F1.5 features: bars alone give AUC 0.30 on val (49 % of non-fight vs 29 % of fight clips have bars) |
| Brightness / contrast | every clip **standardized** to the same mean grey and contrast (train + eval, gain capped 0.5–2.5), then random jitter in training | F1.5 features: brightness alone gives AUC 0.69 on val; jitter alone only blurred the gap (sim: 1.0 → 0.92), standardizing removes it (→ 0.54) |
| Quality side | 240 px for now; **chosen on RWF-2000 val** with `check_shortcut.py --quality-sides 240 200 180 160` | Sharpness still separates after the 240 bottleneck (F1.5: AUC 0.29 even on 240 px copies); the best side depends on the data, not on synthetic tests |
| Training augmentation | quality degradation p = 0.5 (random down-up scale to 112–240 px + JPEG q 35–90), random crop, horizontal flip p = 0.5 | Makes sharpness/compression useless as a cue; same random choice for every frame of a clip |
| Temporal sampling | `uniform`: 16 frames over the whole 5 s clip (train: random frame per segment, eval: middle) | F1.1 defines the score per 5 s window, so the whole window is covered |
| | `stride`: for X3D-type models (consecutive frames every *k*) | Matches how those models were pretrained; chosen with the preset |
| Spatial | resize short side → crop square (`crop_size`) | No letterbox padding: pad bars would expose the aspect ratio (another shortcut) |
| Evaluation crops | 1 (centre) by default, **3 (start/centre/end) available** | 16:9 centre crop drops about half of the width (224 of 455 px); a fight at the edge can be cut out |
| Model-specific values | presets: `x3d_s`, `x3d_m`, `r2plus1d_18`, `videomae_base`, `default` | F1.5 picks the model; F2.1 only selects the preset, no code change |
| Clip cache | each clip decoded **once**, stored at 240 p as H.264 (CRF 18) | Loading a 720p clip: 2.6 s → 0.14 s (18×); same codec for every clip (no codec shortcut) |
| Labels | `fight` = 1, `non_fight` = 0, `uncertain` dropped | F1.1 section 2 |
| Paths | `clip_path` prefix replaced (`/content/RWF-2000` → anywhere) | Ahmed's CSV stores Colab paths |
| **Person-centred ROI (option for F1.5)** | crop around **people who stay close** (from the team's tracking output), cut from the **full-resolution** frame, then 240 px | High, wide college cameras: a 110 px person becomes ~24 px in a full-frame input, **~119 px** in the ROI input (section 3b) |
| ROI fallback (no close pair) | training: crop around everybody (`people`); live: **skip** the window | Whole frame for no-group clips would make "zoomed = fight" a new shortcut; live, no close pair = no fight possible = no GPU spent |
| Pose (only if F1.5 picks it) | YOLO-pose, `[T, M, 17, 3]` normalized (x, y, conf) + mask, slots follow track ids | Coordinates in 0..1 do not depend on resolution; slots go to the largest people in the clip |

### 2. Pipeline

```text
clips_rwf_split.csv (F1.3)
   │  load_clips(): drop uncertain, label 0/1, rebase paths
   ▼
decode_clip()           RGB, every frame resized to short side 240 while decoding
   │                    (or the 240p cache built once by scripts/build_cache.py)
   ▼
sample_indices()        uniform 16 over 5 s  |  stride k (X3D)
   ▼
spatial_pipeline()      train: degrade (p) → resize short side → random crop → flip (p)
   │                    eval:  resize short side → centre crop (or 3 crops)
   ▼
normalize()             float32, (x/255 − mean) / std, layout CTHW or TCHW
   ▼
FightClipDataset[i] → {"video": [3, 16, 224, 224], "label": 0/1, "clip_id", "index"}
```

For long videos and live cameras (F3.4), `iter_windows(path, 240, window_s=5, stride_s=1)` gives the 5 s windows every 1 s defined in F1.1, then `ClipLoader.frames_to_input(window.frames, train=False)` gives the same input as in training.

### 3. The resolution shortcut and how F2.2 removes it

Ahmed found (F1.2 §5.1, F1.3) that in RWF-2000 fight clips are mostly 720p and non-fight clips mostly 240p. A network can learn "high-quality video = fight" and still score well on RWF-2000 val, then fail on real cameras.

Two steps:
1. **Same resolution for everything.** Every frame goes through the same 240 p bottleneck before anything else, so after F2.2 all clips have identical sizes. 240 is the lowest common resolution of the large groups (320×240 is the most common size, 700 clips); going higher would only upscale the low-resolution clips.
2. **Same quality range for everything.** A 720p clip shrunk to 240 p is still sharper than a native 240 p clip. The random degradation during training gives both classes the full range of sharpness and JPEG quality, so sharpness stops predicting the label.

**Check:** `scripts/check_shortcut.py` measures, for each quality feature, how well it alone predicts the label (ROC-AUC; 0.5 = no information), at the source, at the model input in evaluation, and at the model input in training.

Result on a **synthetic** dataset that copies the bias (24 "fight" clips at 1280×720, 24 "non-fight" at 320×240, same kind of scene), using Ahmed's exact CSV format:

| feature | source AUC | model_eval AUC | model_train AUC |
|---|---|---|---|
| height | **1.0** | 0.5 | 0.5 |
| width | **1.0** | 0.5 | 0.5 |
| sharpness | **0.095** (gap 0.41) | 0.602 | 0.523 |
| brightness | 0.573 | 0.495 | 0.53 |
| contrast | 0.573 | 0.708 | 0.70 |

Resolution is fully removed and sharpness drops from a strong cue to near chance in training. With only 48 clips an AUC is uncertain by about ±0.15, so the contrast value is not meaningful here. **The real numbers come from notebook sections 5 and 7 (val, 200 clips per class) and must replace this table.**

### 3-real. Result on RWF-2000 val (real data, 400 clips: 200 fight, 200 non-fight)

`check_shortcut.py --splits val --per-class 200 --quality-sides 240 200 180 160`, run on Colab (2026-12-12):

| feature | source AUC | model_eval AUC | model_train AUC |
|---|---|---|---|
| height | 0.749 | **0.5** | **0.5** |
| width | 0.733 | **0.5** | **0.5** |
| black_border | 0.289 | **0.5** | **0.5** |
| sharpness | 0.228 | 0.454 | 0.437 |
| brightness | 0.689 | 0.488 | 0.503 |
| contrast | 0.405 | 0.577 | 0.524 |

Every quality feature that separated the classes in the files (worst: sharpness, gap 0.27) is within 0.08 of chance at the model input.

| quality side | eval worst gap | train worst gap |
|---|---|---|
| **240** | **0.077** | **0.070** |
| 200 | 0.076 | 0.074 |
| 180 | 0.132 | 0.111 |
| 160 | 0.077 | 0.073 |

**Cache and loading (same run, notebook sections 6–8):** 1,976 / 1,976 clips cached, 0 failed, 44 min on Colab (2.7 s per clip, 2 workers). Black bars cut in **800 clips: 495 non-fight (49.5 %) vs 305 fight (31 %)**, the same imbalance as in Mahmoud's F1.5 features. Mean brightness already drops from AUC 0.69 to 0.57 in the cached files from cutting the bars alone (bars made non-fight clips darker). DataLoader: batch `(8, 3, 16, 224, 224)`, **1.54 s per batch of 8 → about 5 min of loading per epoch** (2 workers).

| cached files (val) | source AUC |
|---|---|
| height / width | 0.51 / 0.45 |
| black_border | 0.54 |
| sharpness | 0.49 |
| brightness | 0.57 |
| contrast | 0.51 |

**Found in the previews (results/f2_2_rwf_val/):**
- One non-fight clip kept a top bar with a date ("2012") written in it: the first detector needed the bar to be flat. Fixed: a row is also a bar when ≥ 90 % of its pixels are dark (`borders.py`, test added). The cache above was built before this fix; rebuild it into a **new folder** before F2.4 training (the cache script skips files that already exist).
- The same clip has a TV channel logo burned into the picture. Logos and captions in YouTube clips are another possible cue that no input step can remove in general; F1.6 error analysis should look for it (do high-scoring non-fight clips share logos?).
- Measurement fix: the `black_border` value at model_eval / model_train was measured after the brightness standardization, which turns a remaining black bar grey, so it always read 0.5. It is now measured before that step. The reliable number for this run is the cached-files column (0.54).

**Decision: `quality_short_side = 240`** (best with 200, keeps more detail; 180 is the worst on real data although it was the best on the synthetic set, which is why the side was not chosen from synthetic tests). The single-feature gaps left (≤ 0.08) are small; F2.4 should still report AUC within resolution groups, as F1.5 did.

### 3a. More shortcuts, found in Mahmoud's F1.5 features

Mahmoud's F1.5 (branch `M_Tasks`, `F1.5Fight/feats_motion.csv`) extracted, for all 1,976 clips, "meta" features (no motion at all) and motion features. A classifier on the meta features alone reaches **val AUC 0.78**: RWF-2000 can be "solved" without seeing any fight. Each feature alone, computed from his CSV (val, 400 clips):

| feature (F1.5 name) | val AUC | gap from 0.5 | F2.2 now |
|---|---|---|---|
| height (`meta_h`) | 0.749 | 0.25 | 240 px bottleneck |
| black border (`meta_border`) | 0.302 | 0.20 | **bars cut** (`borders.py`) |
| brightness (`meta_bright`) | 0.687 | 0.19 | **standardize + jitter** |
| sharpness (`meta_lap`) | 0.357 | 0.14 | degradation; **side to choose on real data** |
| sharpness on 240 px copies (`feats_motion_deg.csv`) | 0.294 | 0.21 | (same) |
| aspect ratio (`meta_aspect`) | 0.631 | 0.13 | square crop |
| motion (`mot_frac_gt1_mean`) — what we want the model to learn | 0.793 | 0.29 | kept |

(Motion features keep the same AUC on the 240 px copies: 0.756 → 0.756 in train, so motion is real signal, not resolution.)

**Fixes and checks (synthetic set copying all the biases at once: "fight" 1280×720 and brighter, "non-fight" 320×240, darker, with black bars):**

| feature | source | model_eval | model_train |
|---|---|---|---|
| height / width | 1.0 | 0.5 | 0.5 |
| black_border | 0.0 | **0.5** | **0.5** |
| brightness | 1.0 | 0.617 | **0.543** |
| contrast | 0.0 | 0.487 | 0.541 |
| sharpness (240 px) | 0.0 | 0.978 | 0.747 |
| sharpness (180 px) | 0.0 | 0.544 | 0.611 |

Black bars and brightness are handled. Sharpness depends on the bottleneck size in a non-monotonic way (synthetic: 240 → 0.98, 180 → 0.54, 160 → 0.82), so it is **not** tuned on synthetic data: `check_shortcut.py --quality-sides 240 200 180 160` compares the sides on RWF-2000 val, and the side with the smallest worst gap becomes `quality_short_side` (notebook section 5 → 6).

### 3b. Person-centred ROI input (fixes small people and frame edges)

**Problem.** College cameras are high and wide. With the full-frame input, every 1080p frame is shrunk to 240 px: a person 110 px tall becomes ~24 px, too small to see a punch. The centre crop also drops about half of a 16:9 frame, so a fight at the edge can be cut out.

**Solution (`fight_model/roi.py`).** The detection + tracking pipeline already finds every person (Task 2 / 3, `tracking.jsonl`). For each 5 s window:
1. two people are *close* when their box centres are at most one body height apart (`near_factor = 1.0`);
2. a pair counts if it is close in at least 10 % of the window's frames (min 3), so people walking past each other are ignored;
3. close pairs are joined into groups (A close to B, B close to C → one group);
4. the ROI is the box around the group **in the frames where they are close** (where a fight would happen), +25 % margin, made square inside the frame;
5. the ROI is cut from the **original full-resolution** frame and only then resized to the 240 px quality side, so the resolution shortcut stays closed.

Each group keeps its `track_ids`: these are the people the alert is about (F3.1 `involved_track_ids`, F3.3).

**Result on a synthetic 1080p "college camera" scene** (two 110 px people meet and stay together, a third stands far away): one group, ids (1, 2), the lonely person and the walking path are left out, and the person is **24 px** tall in the full-frame input vs **119 px** in the ROI input (5×).

**Tried on the team's real video (palace + `api/samples/final_tracking_output.jsonl`)**, `scripts/demo_roi.py`:
- The tracking sample was made on an 848×464 copy while the video is 1280×720: boxes are now **scaled automatically** to the video actually decoded (first run without this cropped the wrong place).
- In a crowd every neighbour is "close". The first version chained everybody into one group covering half the frame; groups are now built from **pairs**, merged only while the group stays within 4 person heights (`max_group_size`), at most 4 groups per window.
- Palace is filmed at eye level with large people, so each ROI is a large square placed where the people are; together the ROIs cover the left, centre and right of the frame (no lost edges). The zoom gain is for **far** people (high cameras), not for this video.
- In a dense crowd a group can still list many ids (everybody inside the ROI). For the alert, F3.3 should narrow `involved_track_ids` (e.g. the strongest pair).
- Speed: only the frames the model uses (16 of 150) are decoded, once per window for all crops: **0.3 s per window** on one CPU core (was 2.2 s); the 10.9 s palace video runs in 5.5 s including decoding.

**A new shortcut to watch.** In RWF-2000 almost every fight clip will have a close pair, many non-fight clips will not. If no-group clips used the whole frame, "zoomed-in crop" would mean fight. So training clips without a group are cut around **everybody detected** (`--roi-fallback people`), and `cache_report.json` lists the ROI mode per label (`mode_by_label`). `check_shortcut.py` adds `roi_area_fraction` (share of the frame inside the crop) to the AUC table; it must stay near 0.5.

**Live cameras (F3.4).** `iter_windows(..., keep_full=True)` keeps full-resolution frames as JPEG (~30–60 MB per 5 s 1080p window instead of ~900 MB raw); `window_inputs(window, tracks, fps, loader, fallback="skip")` returns one input per group. A window where nobody is close returns nothing, so the fight model runs only when it could matter. This also answers part of the compute question (R-07): on a quiet campus most windows are skipped.

**For F1.5.** Both inputs are ready; compare them with the same model:

```bash
python scripts/build_cache.py --csv clips_rwf_split.csv --out-dir cache_full                       # full frame
python scripts/track_clips.py --csv clips_rwf_split.csv --tracks-dir tracks                        # GPU, once
python scripts/build_cache.py --csv clips_rwf_split.csv --out-dir cache_roi --tracks-dir tracks    # person ROI
```

RWF-2000 people are mostly large, so the ROI will gain little there; its value shows on the college cameras (far and edge variants of the campus test set, `F2_Campus_Data_Plan.md`).

### 4. Clip cache

`scripts/build_cache.py` decodes each clip once with the same code as training and writes it as a small H.264 file. It also writes `clips_cached.csv` (same rows and columns, `clip_path` pointing to the cached file, plus `orig_width`, `orig_height`, `orig_fps`, `orig_frames`) and `cache_report.json` (failures, time). It can be re-run: clips already cached are skipped.

| Load one 5 s clip (CPU, 1 core) | original file | cached |
|---|---|---|
| 1920×1080 | 5.75 s | — |
| 1280×720 | 2.59 s | **0.14 s** |
| 320×240 | 0.28 s | ~0.14 s |

(Synthetic MJPG files; real RWF-2000 files may decode faster, but the order of magnitude holds. Notebook section 8 measures the real loading time per epoch.)

Note: training uses the cache (re-encoded with CRF 18), while inference (F3.4) reads the camera directly. CRF 18 is visually near-lossless and the JPEG augmentation covers stronger compression, so this difference is expected to be small. F6.2 should still compare scores on a few clips both ways.

### 5. Interface for F2.3 / F2.4 / F3.4

```python
from fight_model import get_config, load_clips, FightClipDataset, ClipLoader, iter_windows

cfg   = get_config("x3d_m")                       # preset chosen in F1.5 / F2.1
train = load_clips("clips_cached.csv", ["train"])
val   = load_clips("clips_cached.csv", ["val"])
ds_tr = FightClipDataset(train, cfg, train=True, seed=0)     # call ds_tr.set_epoch(e) each epoch
ds_va = FightClipDataset(val, cfg.with_overrides(eval_crops=3), train=False)
# torch.utils.data.DataLoader(ds_tr, batch_size=8, shuffle=True, num_workers=2) works directly

loader = ClipLoader(cfg)                                     # inference on a long video (F3.4)
for w in iter_windows("camera.mp4", cfg.quality_short_side):  # 5 s windows, 1 s stride
    x = loader.frames_to_input(w.frames, train=False)        # same input as training
    # score = model(x) ; event row: w.start_s, w.end_s, score  -> F1.4 event mode / F3.2

# person-ROI version (F3.4): one input per group of close people, nothing if nobody is close
from fight_model.roi import load_tracking_jsonl, window_inputs
tracks = load_tracking_jsonl("tracking.jsonl")              # Task 2 / 3 output for the same video
for w in iter_windows("camera.mp4", cfg.quality_short_side, keep_full=True):
    for group, x in window_inputs(w, tracks, fps=30, loader=loader, fallback="skip"):
        ...  # score = model(x); involved_track_ids = group.track_ids
```

Shapes: one view → `[C, T, H, W]` (`TCHW` for VideoMAE); several views (eval with `eval_views > 1` or `eval_crops = 3`) → `[V, C, T, H, W]`. F2.3 averages the scores of the views. Predictions for F1.4 are written as `clip_id,score`.

### 6. Presets

| Preset | Frames | Sampling | Short side → crop | Mean / std | Layout |
|---|---|---|---|---|---|
| `default` | 16 | uniform | 256 → 224 | 0.45 / 0.225 | CTHW |
| `x3d_s` | 13 | stride 6 | 182 → 160 | 0.45 / 0.225 | CTHW |
| `x3d_m` | 16 | stride 5 | 256 → 224 | 0.45 / 0.225 | CTHW |
| `r2plus1d_18` | 16 | uniform | 128 → 112 | Kinetics (torchvision) | CTHW |
| `videomae_base` | 16 | uniform | 224 → 224 | ImageNet | TCHW |

Values are the ones published with each pretrained model (PyTorchVideo, torchvision, HuggingFace). F2.1 confirms them against the exact weights used.

### 7. Testing done

`python -m pytest -q` → **81 passed** (the 4 model tests need torch + torchvision) (synthetic videos generated by the tests).

| Check | Result |
|---|---|
| 1920×1080, 1280×720, 320×240, 398×224, 406×720 (portrait), grayscale | all decoded to short side 240, 3 channels; identical model input shape |
| Frame order | the frame number written into each test frame is read back in order |
| Missing file, non-video file, clip longer than the limit | `ClipReadError` with a clear message |
| Uniform sampling | covers the whole clip, one frame per segment, deterministic in eval, random in train |
| Clips shorter than needed | no index past the end (last frame repeated) |
| Stride sampling, 3 eval views | correct spacing; views start at 0 and end at the last frame |
| Sliding windows | 12 s video → 8 windows of 5 s (0–5 … 7–12); 12.5 s → extra window ending at 12.5 s; 3 s video → one window |
| Augmentation | same crop / flip for every frame; degradation keeps shape, lowers sharpness; seeded runs repeat, new epoch changes |
| All presets | expected shapes, including `TCHW` for VideoMAE; 3-crop eval covers both edges |
| CSV loading | Ahmed's exact header; `uncertain` dropped; split filter; path rebase; unknown label / duplicate id / missing column refused |
| Cache script end to end | F1.3-style CSV → cache → `clips_cached.csv` → dataset item |
| Pose slots | same person keeps the same slot when the detector order changes; smallest person dropped; empty frames padded |
| ROI grouping | the meeting pair is found, the lonely person and people only passing by are ignored; ROI square, inside the frame, built from the "close" frames |
| ROI zoom | 1080p scene, 110 px people: 24 px (full frame) → 119 px (ROI) |
| Crowd / 3-person fight / resized tracking | 10 people side by side → no group wider than 4 heights; 3 fighters → one group; tracking at half size → same crop |
| Live ROI | full-res JPEG windows, crop per group, `skip` / `people` / `full` fallbacks; frame ids match `tracking.jsonl` |
| ROI cache end to end | tracking files → ROI cache → `roi_mode` per label in the report → dataset; missing tracking file reported, not a crash; `roi_area_fraction` in the shortcut table |
| `track_clips.py` wiring | run against a stub of `ml/Task_2_Person_Detection` (same function names): one file per clip, failures reported, resume skips done clips |
| Black bars | letterbox and pillarbox found (±2 px); no bars → no crop; **dark noisy night scene not cut**; a dark object in one frame not cut; almost-all-black clip kept whole; decoding cuts bars before the 240 bottleneck |
| Brightness | standardize → same mean for dark and bright clips, gain capped for flat night clips; jitter: one setting per clip, never at eval; a 40-grey-level class gap: AUC 1.0 → near 0.5 |
| Quality sweep | `--quality-sides` writes the comparison table |
| Bars with text, bar measure | a bar with a timestamp is cut; a bar left in place is still measured after standardizing (`--keep-black-borders`) |
| **Real F1.3 file** (`clips_rwf_split.csv`, branch `Ahmed`) | loads 1,976 clips: train 776 fight / 800 non-fight, val 200 / 200 (same as F1.3 §5.1); no group in both splits; subtypes 906 normal, 68 crowd, 14 fall, 5 play, 4 hug, 3 sport |

**Not tested yet:** the real RWF-2000 videos (not in the repo, 9.4 GB) → notebook; `track_clips.py` with the real YOLO11m + BoT-SORT (only its wiring is tested; needs a GPU runtime); `PoseExtractor` with the real `ultralytics` model (only the slot logic is tested).

### 8. How to run

```bash
pip install -r requirements.txt
python -m pytest -q
python scripts/preview_clip.py --video clip.avi --out preview.jpg
python scripts/check_shortcut.py --csv clips_rwf_split.csv --splits val --new-prefix /path/to/RWF-2000 --per-class 200
python scripts/build_cache.py   --csv clips_rwf_split.csv --new-prefix /path/to/RWF-2000 --out-dir fight_cache_240 --workers 2
```

On Colab: `Run_F2_2_Colab.ipynb`, top to bottom. It downloads RWF-2000 from Zenodo itself (Ahmed's F1.3 steps) and Ahmed's split CSV from the repo; no other upload needed.

### 9. Open items

1. **F1.5 (Mahmoud):** the approach decides the preset (F2.1), and **full frame vs person ROI** must be compared (section 3b). If it is pose-based, `fight_model/pose.py` is ready; pose should then run on the ROI crops, not on 240 p full frames.
2. **Campus test set (R-01, R-02):** `F2_Campus_Data_Plan.md` — permissions this week, then staged fights, hard negatives and ≥ 10 camera-hours of ordinary footage. Without it, no number says how the system works on our cameras.
3. **Compute (R-07):** measured in F2.1 once the model is known: time per window (detector + tracker + fight model) on the demo GPU × cameras. The ROI `skip` fallback runs the fight model only when people are close.
4. **Real-data run:** done (section 3-real): shortcut check, quality side 240, cache, DataLoader speed. Rebuild the cache once with the bar-with-text fix before F2.4. Section 10 (ROI cache, GPU ~3 h) not run yet.
5. **F1.4 numbers vs F1.3 files:** the F1.4 README reports 1,281 train / 322 val clips (1,603 total), the current F1.3 files have 1,576 / 400 (1,976). F1.5 already uses the current files (1,976, 0 missing); F1.4's own README should be updated.
8. **F1.5 code:** `f1_5_baselines.py`, `fight_common.py` are not in the repo (only the notebook and outputs), so the exact definition of `meta_border` etc. cannot be checked yet.
6. **No test set yet** (F1.3: comes from CCTV-Fights / UCF-Crime / the campus plan). Everything F2.4 reports on RWF-2000 is a validation number.
7. **Folder name:** this folder is `ml/F2_Fight_Model/`, next to `ml/Task_2_Person_Detection/`. The other fight folders (`ml/Fight (5)/...`, `F1.4/` and `F1.5Fight/` at the root) should follow the same pattern under `ml/` before merging.

### Files

| File | What |
|---|---|
| `fight_model/config.py` | `ClipInputConfig`, presets |
| `fight_model/video.py` | decoding at 240 p, sampling, sliding windows |
| `fight_model/transforms.py` | degradation, crop, flip, 3 crops, normalize |
| `fight_model/data.py` | F1.3 CSV loader, `ClipLoader`, `FightClipDataset` |
| `fight_model/cache.py` | 240 p H.264 cache |
| `fight_model/shortcut.py` | ROC-AUC and quality features |
| `fight_model/borders.py` | black bar detection and removal |
| `fight_model/roi.py` | person-centred ROI: groups of close people, crops, live helper |
| `fight_model/pose.py` | pose input (only if F1.5 picks pose) |
| `scripts/build_cache.py` | full-frame or ROI cache (`--tracks-dir`) |
| `scripts/track_clips.py` | Task 2 detection + tracking on every training clip (GPU) |
| `scripts/check_shortcut.py`, `preview_clip.py` | checks |
| `scripts/demo_roi.py` | ROI groups and crops on a real video + its tracking.jsonl (pictures per window) |
| `F2_Campus_Data_Plan.md` | campus test set, hard negatives, false alarms per hour |
| `fight_model/model.py` | F2.1 / F2.3: backbone + fight head, checkpoint loading |
| `fight_model/metrics.py` | F2.4: AUC, F1.4 threshold rule, AUC by resolution |
| `scripts/setup_check.py` | F2.1 check (weights vs preset, forward, ms per clip) |
| `scripts/train.py` | F2.3 + F2.4 training, threshold, report, F1.4 evaluation |
| `scripts/predict.py` | F2.3 scores: clips or long videos (F1.4 formats) |
| `Run_F2_Model_Colab.ipynb` | F2.1–F2.4 on Colab T4 from the Drive cache |
| `tests/` | 81 tests |
| `Run_F2_2_Colab.ipynb` | real-data run |
