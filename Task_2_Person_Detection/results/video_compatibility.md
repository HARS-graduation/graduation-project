# Video compatibility check (Task 2.5)

**Date:** 2026-12-02 | `scripts/run_pipeline.py` with **no options** (defaults only), 8 frames per video, CPU.
All test videos were made from palace with ffmpeg so they contain people, except the empty one.

| Video | Size | FPS | Codec / container | Detector input (auto) | Lost-track buffer (3 s) | Result |
|---|---|---|---|---|---|---|
| Phone, vertical | 1080×1920 | 30 | H.264 / mp4 | 960 | 90 | OK, 10 people |
| Rotation stored as metadata | 720×1280 after rotation | 30 | H.264 / mp4 | 640 | 90 | OK, 8 people, JSON uses the rotated size |
| Tiny, low FPS | 320×180 | 10 | MJPEG / avi | 640 | 30 | OK, 11 people |
| High FPS | 1280×720 | 60 | H.264 / mov | 640 | 180 | OK, 10 people |
| 4K | 3840×2160 | 30 | H.264 / mkv | 1280 | 90 | OK, 17 people |
| No people | 1280×720 | 25 | H.264 / mp4 | 640 | 75 | OK, empty frames (valid JSON) |
| HEVC (iPhone style) | 1280×720 | 30 | H.265 / mp4 | 640 | 90 | OK, 11 people |
| VP9 | 1280×720 | 30 | VP9 / webm | 640 | 90 | OK, 10 people |
| Grayscale | 1280×720 | 30 | H.264 / mp4 | 640 | 90 | OK, 10 people |

Every output frame passed the backend schema validation.

Check that defaults keep the published results: palace with the new defaults gives detector input 640 and buffer 90,
and the first 60 frames of tracks are identical, row by row, to `results/final_pipeline/tracks_mot.txt`.

**What this shows:** the pipeline runs on any common video without settings and adapts the two size- and FPS-dependent
settings. **What it does not show:** accuracy on these videos (no ground truth). Night scenes, very crowded scenes or
cameras much higher than palace can still give more misses and ID switches. The 4K video found more people at
input 1280 than palace at 640 (17 vs 10–11 in the same scene); whether all of them are correct was not measured.
