# Task 1.1 — Dataset Selection & Data Inspection (DS-1)
Owner: Ahmed | Date: 2026-11-28

## 1. Decision
- **Main dataset:** the "palace" video (external source, file `11678354-palace.mp4`). We use it to run the whole pipeline (Detection → Tracking → JSON → Backend → Frontend) and to evaluate tracking after building a ground truth (Task 1.2).
- **Optional addition:** one or two MOT17 train sequences for numeric evaluation, because their ground truth is ready.
- **Why this video:** medium-density pedestrians, natural motion, real occlusions, and high image quality.

## 2. Specifications
| Item | Value |
|---|---|
| Resolution | 1280x720 |
| FPS | 30 |
| Frames | 329 |
| Duration | ~10.97 s |
| Codec | H.264 (+ AAC audio) |
| Size | ~5.9 MB |
| Blur (Laplacian variance) | mean 796 / min 672 → sharp image |
| Brightness | 128.5/255 → balanced lighting |
| Camera motion | mean 0.55 px/frame, max 2.04, total drift ~(74, 43) px → handheld camera with slight motion (almost static) |

## 3. Inspection notes (from sample frames)
- Outdoor scene (a palace), people walking in all directions, about 10-20 people per frame.
- **Real tracking challenges:**
  - Occlusion: a person close to the camera (white cap, green jacket) hides people behind her.
  - People entering and leaving the frame.
  - People very close together or moving together (a group in similar yellow vests → ID-switch risk).
  - Very different sizes (large near, small far).
  - Children and people wearing masks.
- No noticeable lighting change or blur.

## 4. Limitations
- **Only 10 seconds (329 frames):** few tracks, so the statistics are weak. The evaluation is a practical demonstration more than a benchmark.
- No ready ground truth → one had to be built in 1.2 (we used a detector draft with ID corrections by code and visual review; see Task 1.2).
- Handheld camera: slight drift, not exactly a fixed CCTV.
- Single camera, no multi-camera (outside the Core anyway).
- **Video source:** [TODO — Ahmed: write the source/link]  |  **License:** [TODO]

## 5. Next step
Task 1.2: build the ground truth (boxes + track IDs) in MOT format and set up the metrics (MOTA, IDF1, ID Switches, and others) with `motmetrics`.
