"""Task 1.1 - Video inspection. Usage: python inspect_video.py video.mp4 out_dir"""
import sys, os, json, cv2, numpy as np

video, out = sys.argv[1], sys.argv[2]
os.makedirs(os.path.join(out, "samples"), exist_ok=True)
cap = cv2.VideoCapture(video)
fps = cap.get(cv2.CAP_PROP_FPS)
W = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)); H = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
blur, bright, shifts, prev = [], [], [], None
i = 0
while True:
    ok, f = cap.read()
    if not ok: break
    g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)
    blur.append(cv2.Laplacian(g, cv2.CV_64F).var())
    bright.append(g.mean())
    if prev is not None:  # global camera shift between consecutive frames
        (dx, dy), _ = cv2.phaseCorrelate(np.float32(prev), np.float32(g))
        shifts.append((dx, dy))
    prev = g
    if i % 30 == 0: cv2.imwrite(os.path.join(out, "samples", f"frame_{i:04d}.jpg"), f)
    i += 1
s = np.array(shifts); mag = np.hypot(s[:, 0], s[:, 1])
cum = np.cumsum(s, axis=0)
info = {
 "file": os.path.basename(video), "resolution": f"{W}x{H}", "fps": fps,
 "frames": i, "duration_s": round(i / fps, 2),
 "blur_laplacian_mean": round(float(np.mean(blur)), 1),
 "blur_laplacian_min": round(float(np.min(blur)), 1),
 "brightness_mean": round(float(np.mean(bright)), 1),
 "camera_shift_px_per_frame_mean": round(float(mag.mean()), 2),
 "camera_shift_px_per_frame_max": round(float(mag.max()), 2),
 "camera_total_drift_px": [round(float(cum[-1][0]), 1), round(float(cum[-1][1]), 1)],
 "camera_static": bool(mag.mean() < 0.5),
}
json.dump(info, open(os.path.join(out, "video_info.json"), "w"), indent=2, ensure_ascii=False)
print(json.dumps(info, indent=2, ensure_ascii=False))
