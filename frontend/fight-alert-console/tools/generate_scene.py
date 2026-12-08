"""Generate the synthetic fight-scene feed and its exact ground truth.

The console ships with a mock feed because the fight pipeline (F2.4 / F3.4) is
not connected yet. Every pixel box drawn here is also written to
``data/scene.js`` / ``data/scene.json``, so the highlight overlay can be checked
against an exact truth instead of a hand-written expectation.

Run from the package root:

    python tools/generate_scene.py
"""

from __future__ import annotations

import json
import math
import os

from PIL import Image, ImageDraw, ImageFilter

W, H = 960, 540
FPS = 10
N = 72
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FRAME_DIR = os.path.join(ROOT, "frames")
DATA_DIR = os.path.join(ROOT, "data")
os.makedirs(FRAME_DIR, exist_ok=True)
os.makedirs(DATA_DIR, exist_ok=True)

# Fixed clock so screenshots and reports stay reproducible.
STREAM_START = "2026-12-08T10:15:00.000Z"

PEOPLE = {
    "T-201": {"gid": "GID-4201", "jacket": (58, 126, 214), "skin": (214, 178, 148)},
    "T-202": {"gid": "GID-4202", "jacket": (192, 62, 54), "skin": (196, 156, 124)},
    "T-203": {"gid": "GID-4203", "jacket": (42, 148, 104), "skin": (224, 190, 158)},
}


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def backdrop() -> Image.Image:
    img = Image.new("RGB", (W, H), (24, 32, 42))
    draw = ImageDraw.Draw(img)

    # Wall gradient.
    for y in range(H):
        t = y / H
        draw.line(
            [(0, y), (W, y)],
            fill=(
                int(lerp(38, 52, t)),
                int(lerp(47, 61, t)),
                int(lerp(60, 76, t)),
            ),
        )

    # Wall panels and seams.
    for x in range(40, W, 160):
        draw.rectangle([x, 40, x + 132, 330], outline=(52, 64, 78), width=2)
        draw.rectangle([x + 7, 47, x + 125, 323], outline=(46, 57, 70), width=1)
    for y in (330, 338):
        draw.line([(0, y), (W, y)], fill=(20, 27, 35), width=2)

    # Floor with perspective lines.
    draw.rectangle([0, 340, W, H], fill=(48, 54, 62))
    for i in range(-6, 14):
        x = i * 90
        draw.line([(x, 340), (x + 260, H)], fill=(55, 62, 70), width=1)
    for y in range(360, H, 34):
        draw.line([(0, y), (W, y)], fill=(45, 51, 58), width=1)

    # Ceiling lights and their pools.
    for x in (190, 480, 770):
        draw.rectangle([x - 46, 8, x + 46, 20], fill=(218, 226, 235))
        glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        gdraw = ImageDraw.Draw(glow)
        gdraw.ellipse([x - 150, 20, x + 150, 430], fill=(220, 232, 244, 32))
        img = Image.alpha_composite(img.convert("RGBA"), glow).convert("RGB")

    # Door + exit sign for a bit of depth.
    draw.rectangle([742, 176, 872, 338], fill=(30, 39, 49), outline=(58, 70, 84), width=2)
    draw.rectangle([756, 190, 858, 326], fill=(24, 32, 41), outline=(48, 59, 72), width=1)
    draw.rectangle([788, 150, 826, 168], fill=(22, 92, 52))
    ImageDraw.Draw(img).text((793, 153), "EXIT", fill=(196, 240, 210))

    # Soft vignette.
    vignette = Image.new("L", (W, H), 0)
    vdraw = ImageDraw.Draw(vignette)
    vdraw.ellipse([-260, -180, W + 260, H + 220], fill=110)
    vignette = vignette.filter(ImageFilter.GaussianBlur(90))
    dark = Image.new("RGB", (W, H), (16, 21, 28))
    img = Image.composite(img, dark, vignette)
    return img


def body_box(x: float, base: float, height: float) -> list[float]:
    width = height * 0.38
    return [
        round(x - width / 2, 1),
        round(base - height, 1),
        round(x + width / 2, 1),
        round(base, 1),
    ]


def draw_person(
    draw: ImageDraw.ImageDraw,
    x: float,
    base: float,
    height: float,
    palette: dict,
    phase: float = 0.0,
    lean: float = 0.0,
    arms: str = "walk",
    alpha: int = 255,
) -> None:
    """Draw a simple but readable silhouette. Coordinates are feet + height."""
    head_r = height * 0.105
    shoulder_y = base - height * 0.79
    hip_y = base - height * 0.44
    head_y = base - height * 0.90
    cx = x + lean

    def shade(rgb: tuple[int, int, int], factor: float) -> tuple[int, int, int]:
        return tuple(max(0, min(255, int(c * factor))) for c in rgb)

    jacket = palette["jacket"]
    skin = palette["skin"]
    dark = shade(jacket, 0.55)

    # Shadow.
    draw.ellipse(
        [x - height * 0.20, base - 8, x + height * 0.20, base + 10],
        fill=(20, 24, 29),
    )

    # Legs.
    step = math.sin(phase) * height * 0.10
    draw.line(
        [(cx - height * 0.055, hip_y), (cx - height * 0.075 + step, base)],
        fill=shade(jacket, 0.45),
        width=max(4, int(height * 0.055)),
    )
    draw.line(
        [(cx + height * 0.055, hip_y), (cx + height * 0.075 - step, base)],
        fill=shade(jacket, 0.40),
        width=max(4, int(height * 0.055)),
    )

    # Torso.
    draw.polygon(
        [
            (cx - height * 0.105, shoulder_y),
            (cx + height * 0.105, shoulder_y),
            (cx + height * 0.090, hip_y + 6),
            (cx - height * 0.090, hip_y + 6),
        ],
        fill=jacket,
    )
    draw.line(
        [(cx, shoulder_y + 4), (cx, hip_y)],
        fill=shade(jacket, 0.72),
        width=2,
    )

    # Arms.
    arm_w = max(3, int(height * 0.040))
    if arms == "fight":
        swing = math.sin(phase) * 0.9
        left = (cx - height * 0.18, shoulder_y - height * 0.05 - swing * height * 0.08)
        right = (cx + height * 0.20, shoulder_y - height * 0.02 + swing * height * 0.09)
        draw.line(
            [(cx - height * 0.09, shoulder_y + 4), left],
            fill=jacket,
            width=arm_w,
        )
        draw.line(
            [(cx + height * 0.09, shoulder_y + 4), right],
            fill=jacket,
            width=arm_w,
        )
        draw.ellipse(
            [left[0] - 5, left[1] - 5, left[0] + 5, left[1] + 5], fill=skin
        )
        draw.ellipse(
            [right[0] - 5, right[1] - 5, right[0] + 5, right[1] + 5], fill=skin
        )
    else:
        draw.line(
            [
                (cx - height * 0.085, shoulder_y + 5),
                (cx - height * 0.13 - step * 0.4, hip_y - height * 0.02),
            ],
            fill=jacket,
            width=arm_w,
        )
        draw.line(
            [
                (cx + height * 0.085, shoulder_y + 5),
                (cx + height * 0.13 + step * 0.4, hip_y - height * 0.02),
            ],
            fill=jacket,
            width=arm_w,
        )

    # Head + hair.
    draw.ellipse(
        [cx - head_r, head_y - head_r, cx + head_r, head_y + head_r], fill=skin
    )
    draw.chord(
        [cx - head_r, head_y - head_r, cx + head_r, head_y + head_r],
        185,
        355,
        fill=shade(skin, 0.30),
    )
    draw.line(
        [(cx - head_r * 0.65, head_y + head_r * 0.85), (cx + head_r * 0.65, head_y + head_r * 0.85)],
        fill=skin,
        width=3,
    )


def fighter_positions(i: int) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    # Approach, scuffle, then separate.
    if i < 16:
        t = i / 15
        x1 = lerp(232, 418, t)
        x2 = lerp(688, 548, t)
        lean1 = lean2 = 0.0
    elif i <= 52:
        t = (i - 16) / 36
        x1 = 418 + math.sin(t * math.pi * 5.0) * 7
        x2 = 548 + math.sin(t * math.pi * 5.0 + 1.8) * 7
        lean1 = 8 + math.sin(t * math.pi * 7.0) * 5
        lean2 = -8 + math.sin(t * math.pi * 7.0 + 2.2) * 5
    else:
        t = clamp01((i - 52) / 19)
        x1 = lerp(418, 372, t)
        x2 = lerp(548, 606, t)
        lean1 = lerp(6, 0, t)
        lean2 = lerp(-6, 0, t)
    h1 = 184 + math.sin(i * 0.35) * 2
    h2 = 172 + math.sin(i * 0.31 + 1.2) * 2
    return (x1, 452, h1), (x2, 466, h2), lean1, lean2


def render(i: int) -> tuple[Image.Image, list[dict]]:
    img = backdrop()
    draw = ImageDraw.Draw(img, "RGBA")
    tracks: list[dict] = []

    # Bystander crosses the back of the scene.
    bx = lerp(110, 838, i / (N - 1))
    b_base = 404
    b_h = 112
    if 18 <= i <= 52:
        # Keeps walking, deliberately not part of the fight.
        draw_person(draw, bx, b_base, b_h, PEOPLE["T-203"], phase=i * 0.55)
    else:
        draw_person(draw, bx, b_base, b_h, PEOPLE["T-203"], phase=i * 0.55)
    tracks.append(
        {
            "track_id": "T-203",
            "global_id": "GID-4203",
            "bbox": body_box(bx, b_base, b_h),
            "confidence": round(0.93 - 0.02 * (i / N), 3),
            "role": "bystander",
        }
    )

    (x1, b1, h1), (x2, b2, h2), lean1, lean2 = fighter_positions(i)
    fighting = 18 <= i <= 52
    arms = "fight" if fighting else "walk"
    phase = i * 1.35
    draw_person(draw, x1, b1, h1, PEOPLE["T-201"], phase=phase, lean=lean1, arms=arms)
    draw_person(draw, x2, b2, h2, PEOPLE["T-202"], phase=phase + 2.4, lean=lean2, arms=arms)

    if fighting:
        mid_x = (x1 + lean1 + x2 + lean2) / 2
        mid_y = (b1 - h1 * 0.76 + b2 - h2 * 0.76) / 2
        pulse = 0.5 + 0.5 * math.sin(i * 1.7)
        draw.ellipse(
            [mid_x - 34, mid_y - 26, mid_x + 34, mid_y + 30],
            fill=(220, 60, 48, int(26 + 22 * pulse)),
        )
        for k in range(3):
            angle = (i * 0.9 + k * 2.1) % (2 * math.pi)
            r0 = 26 + 6 * k
            draw.arc(
                [mid_x - r0 - 26, mid_y - r0 - 20, mid_x + r0 + 26, mid_y + r0 + 20],
                math.degrees(angle),
                math.degrees(angle) + 34,
                fill=(255, 176, 92, 190),
                width=3,
            )

    tracks.append(
        {
            "track_id": "T-201",
            "global_id": "GID-4201",
            "bbox": body_box(x1, b1, h1),
            "confidence": round(0.95 - 0.02 * (i / N), 3),
            "role": "fighter" if fighting else "person",
        }
    )
    tracks.append(
        {
            "track_id": "T-202",
            "global_id": "GID-4202",
            "bbox": body_box(x2, b2, h2),
            "confidence": round(0.94 - 0.02 * (i / N), 3),
            "role": "fighter" if fighting else "person",
        }
    )

    # Camera grain + timestamp burn-in.
    draw = ImageDraw.Draw(img)
    draw.text((16, 14), "CAM-002  MAIN CORRIDOR", fill=(198, 208, 220))
    draw.text((W - 172, 14), f"2026-12-08 10:15:{i // FPS:02d}", fill=(198, 208, 220))
    return img, tracks


def main() -> None:
    frames = []
    for i in range(N):
        img, tracks = render(i)
        name = f"f{i:03d}.webp"
        img.save(os.path.join(FRAME_DIR, name), "WEBP", quality=84, method=6)
        frames.append(
            {
                "index": i,
                "t": round(i / FPS, 3),
                "file": name,
                "tracks": tracks,
            }
        )

    scene = {
        "version": "1.0",
        "generated_by": "tools/generate_scene.py",
        "camera": {
            "camera_id": "CAM-002",
            "name": "Main Corridor",
            "zone": "Building A",
            "fps": FPS,
            "width": W,
            "height": H,
            "stream_start": STREAM_START,
        },
        "fight_window": {"start_frame": 18, "end_frame": 52, "start_s": 1.8, "end_s": 5.2},
        "events": [
            {
                "event_id": "EVT-1001",
                "event_type": "fight",
                "camera_id": "CAM-002",
                "camera_name": "Main Corridor",
                "zone": "Building A",
                "timestamp": "2026-12-08T10:15:02.000Z",
                "confidence": 0.93,
                "status": "new",
                "track_ids": ["T-201", "T-202"],
                "reason": "two persons, close contact, high motion for 2.4 s",
                "offset_s": 2.0,
            },
            {
                "event_id": "EVT-1002",
                "event_type": "fight",
                "camera_id": "CAM-002",
                "camera_name": "Main Corridor",
                "zone": "Building A",
                "timestamp": "2026-12-08T10:12:40.000Z",
                "confidence": 0.71,
                "status": "confirmed",
                "track_ids": ["T-201", "T-202"],
                "reason": "sustained motion after a short scuffle",
                "offset_s": 2.0,
            },
        ],
        "frames": frames,
    }

    with open(os.path.join(DATA_DIR, "scene.json"), "w", encoding="utf-8") as handle:
        json.dump(scene, handle, indent=1)
    with open(os.path.join(DATA_DIR, "scene.js"), "w", encoding="utf-8") as handle:
        handle.write("/* Generated by tools/generate_scene.py - do not edit. */\n")
        handle.write("window.FIGHT_SCENE = ")
        json.dump(scene, handle, separators=(",", ":"))
        handle.write(";\n")

    print(f"wrote {N} frames, {len(frames)} frame records, {len(scene['events'])} events")


if __name__ == "__main__":
    main()
