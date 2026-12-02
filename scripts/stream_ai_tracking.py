"""Replay AI tracking output into the HORUS ingest endpoint.

The AI team writes one JSON object per line to a file such as
``final_tracking_output.jsonl``. Each line is a complete TrackingFrameIngest
payload. This helper posts the frames in file order to
``POST /api/v1/tracking/ingest`` so the API, the latest-frame cache and the live
WebSocket feed can be exercised without the real pipeline running.

Usage (from the graduation-project folder, with the API already running):

    python scripts/stream_ai_tracking.py
    python scripts/stream_ai_tracking.py --input api/samples/final_tracking_output.jsonl
    python scripts/stream_ai_tracking.py --fps 25
    python scripts/stream_ai_tracking.py --delay-ms 40 --ensure-camera --api-key local-dev-key

Standard library only. The key is read from --api-key, then INGEST_API_KEY.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_INPUT = ROOT / "api" / "samples" / "final_tracking_output.jsonl"


class ApiUnreachable(Exception):
    pass


@dataclass
class ReplayStats:
    sent: int = 0
    accepted: int = 0
    failed: int = 0
    elapsed: float = 0.0


def decode_body(raw: str) -> Any:
    text = raw.strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def error_message(body: Any) -> str:
    if isinstance(body, dict):
        error = body.get("error")
        if isinstance(error, dict) and error.get("message"):
            return str(error["message"])
    if isinstance(body, str) and body:
        return body
    return "no error body returned"


def http_json(
    method: str,
    url: str,
    payload: Any | None = None,
    api_key: str | None = None,
    timeout: float = 15.0,
) -> tuple[int, Any]:
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if api_key:
        headers["X-API-Key"] = api_key

    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, decode_body(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, decode_body(exc.read().decode("utf-8", errors="replace"))
    except urllib.error.URLError as exc:
        raise ApiUnreachable(str(exc.reason)) from exc


def request_with_retries(
    method: str,
    url: str,
    payload: Any | None,
    api_key: str | None,
    retries: int,
    retry_backoff_ms: int,
) -> tuple[int, Any]:
    attempt = 0
    while True:
        try:
            status, body = http_json(method, url, payload=payload, api_key=api_key)
        except ApiUnreachable as exc:
            reason = str(exc)
            if attempt >= retries:
                raise
        else:
            if status < 500 or attempt >= retries:
                return status, body
            reason = f"HTTP {status}"

        attempt += 1
        print(
            f"  retry {attempt}/{retries} in {retry_backoff_ms} ms after {reason}",
            file=sys.stderr,
        )
        if retry_backoff_ms > 0:
            time.sleep(retry_backoff_ms / 1000.0)


def read_frames(path: Path) -> list[dict[str, Any]]:
    frames: list[dict[str, Any]] = []
    raw_lines = path.read_text(encoding="utf-8").splitlines()
    for line_number, line in enumerate(raw_lines, start=1):
        if not line.strip():
            continue
        try:
            frame = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"line {line_number} is not valid JSON: {exc.msg}") from exc
        if not isinstance(frame, dict):
            raise ValueError(f"line {line_number} must contain a JSON object")
        frames.append(frame)
    return frames


def resolve_camera_id(frames: list[dict[str, Any]], override: str | None) -> str:
    if override:
        camera_id = override.strip()
        if not camera_id:
            raise ValueError("--camera-id cannot be empty")
        for frame in frames:
            frame["camera_id"] = camera_id
        return camera_id

    seen: list[str] = []
    for index, frame in enumerate(frames, start=1):
        value = frame.get("camera_id")
        if not isinstance(value, str) or not value.strip():
            raise ValueError(
                f"frame {index} has no camera_id; add it to the file or pass --camera-id"
            )
        camera_id = value.strip()
        frame["camera_id"] = camera_id
        if camera_id not in seen:
            seen.append(camera_id)

    if len(seen) > 1:
        joined = ", ".join(seen)
        raise ValueError(
            f"input mixes several cameras ({joined}); pass --camera-id to replay one stream"
        )
    return seen[0]


def output_delay_ms(fps: float, delay_ms: int | None) -> float:
    if delay_ms is not None:
        return float(max(0, delay_ms))
    if fps > 0:
        return 1000.0 / fps
    return 0.0


def list_cameras(base_url: str, api_key: str | None) -> list[dict[str, Any]]:
    status, body = http_json("GET", f"{base_url}/api/v1/cameras", api_key=api_key)
    if status != 200 or not isinstance(body, list):
        raise RuntimeError(
            f"could not read camera registry ({status}): {error_message(body)}"
        )
    return body


def register_camera(
    base_url: str,
    camera_id: str,
    api_key: str | None,
    fps_target: float,
) -> str:
    payload = {
        "camera_id": camera_id,
        "name": f"AI Replay {camera_id}",
        "zone": "Replay",
        "latitude": 30.0557,
        "longitude": 31.2786,
        "stream_path": f"replay-{camera_id.lower()}",
        "fps_target": fps_target if fps_target > 0 else 25.0,
        "is_active": True,
    }
    status, body = http_json(
        "POST", f"{base_url}/api/v1/cameras", payload=payload, api_key=api_key
    )
    if status == 201:
        return "created"
    if status == 409:
        return "exists"
    raise RuntimeError(
        f"could not register camera '{camera_id}' ({status}): {error_message(body)}"
    )


def check_camera(
    base_url: str,
    camera_id: str,
    api_key: str | None,
    ensure: bool,
    fps_target: float,
) -> bool:
    cameras = list_cameras(base_url, api_key)
    camera = next(
        (item for item in cameras if item.get("camera_id") == camera_id), None
    )

    if camera is None:
        if not ensure:
            print(
                f"Camera '{camera_id}' is not registered. "
                "Re-run with --ensure-camera or register it with POST /api/v1/cameras.",
                file=sys.stderr,
            )
            return False
        result = register_camera(base_url, camera_id, api_key, fps_target)
        print(f"Camera '{camera_id}': {result} via POST /api/v1/cameras")
        return True

    if not camera.get("is_active", False):
        print(
            f"Camera '{camera_id}' is registered but disabled. "
            "Enable it before replaying frames.",
            file=sys.stderr,
        )
        return False

    print(f"Camera '{camera_id}' is registered and active.")
    return True


def stream_frames(
    base_url: str,
    frames: list[dict[str, Any]],
    api_key: str | None,
    delay_ms: float,
    retries: int,
    retry_backoff_ms: int,
) -> ReplayStats:
    stats = ReplayStats()
    started = time.perf_counter()
    total = len(frames)

    for index, frame in enumerate(frames, start=1):
        frame_id = frame.get("frame_id")
        tracks = frame.get("tracks")
        track_count = len(tracks) if isinstance(tracks, list) else 0

        try:
            status, body = request_with_retries(
                "POST",
                f"{base_url}/api/v1/tracking/ingest",
                payload=frame,
                api_key=api_key,
                retries=retries,
                retry_backoff_ms=retry_backoff_ms,
            )
        except ApiUnreachable as exc:
            stats.sent += 1
            stats.failed += 1
            print(
                f"[{index:>4}/{total}] frame_id={frame_id} tracks={track_count} "
                f"-> connection error: {exc}",
                file=sys.stderr,
            )
            break

        stats.sent += 1

        if status == 201:
            stats.accepted += 1
            print(
                f"[{index:>4}/{total}] frame_id={frame_id} tracks={track_count} "
                f"-> {status} accepted"
            )
        else:
            stats.failed += 1
            print(
                f"[{index:>4}/{total}] frame_id={frame_id} tracks={track_count} "
                f"-> {status} {error_message(body)}",
                file=sys.stderr,
            )

        if delay_ms > 0 and index < total:
            time.sleep(delay_ms / 1000.0)

    stats.elapsed = time.perf_counter() - started
    return stats


def print_summary(stats: ReplayStats) -> None:
    throughput = stats.sent / stats.elapsed if stats.elapsed > 0 else 0.0
    print("")
    print("Replay summary")
    print(f"  frames sent    : {stats.sent}")
    print(f"  accepted (201) : {stats.accepted}")
    print(f"  failed         : {stats.failed}")
    print(f"  elapsed        : {stats.elapsed:.2f} s")
    print(f"  throughput     : {throughput:.1f} frames/s")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Replay a JSONL tracking file into POST /api/v1/tracking/ingest.",
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=DEFAULT_INPUT,
        help=(
            "JSONL file with one TrackingFrameIngest per line "
            "(default: api/samples/final_tracking_output.jsonl)"
        ),
    )
    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8000",
        help="API base URL (default: http://127.0.0.1:8000)",
    )
    parser.add_argument(
        "--api-key",
        default=None,
        help="sent as X-API-Key; falls back to the INGEST_API_KEY environment variable",
    )
    parser.add_argument(
        "--camera-id",
        default=None,
        help="override camera_id on every frame, e.g. to replay onto a test camera",
    )
    pacing = parser.add_mutually_exclusive_group()
    pacing.add_argument(
        "--fps",
        type=float,
        default=0.0,
        help="playback rate; 0 sends as fast as the API accepts (default: 0)",
    )
    pacing.add_argument(
        "--delay-ms",
        type=int,
        default=None,
        help="fixed delay between frames in milliseconds; 0 sends as fast as possible",
    )
    parser.add_argument(
        "--retries",
        type=int,
        default=3,
        help=(
            "retries per frame after a transient connection error or HTTP 5xx "
            "(default: 3)"
        ),
    )
    parser.add_argument(
        "--retry-backoff-ms",
        type=int,
        default=200,
        help="delay before each retry in milliseconds (default: 200)",
    )
    parser.add_argument(
        "--ensure-camera",
        action="store_true",
        help="register the target camera with POST /api/v1/cameras when it is missing",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    base_url = args.base_url.rstrip("/")
    api_key = args.api_key or os.getenv("INGEST_API_KEY") or None

    try:
        frames = read_frames(args.input)
    except (OSError, ValueError) as exc:
        print(f"Cannot read input: {exc}", file=sys.stderr)
        return 2

    if not frames:
        print(f"No frames found in {args.input}.", file=sys.stderr)
        return 2

    try:
        camera_id = resolve_camera_id(frames, args.camera_id)
    except ValueError as exc:
        print(f"Invalid input: {exc}", file=sys.stderr)
        return 2

    try:
        if not check_camera(
            base_url,
            camera_id,
            api_key,
            args.ensure_camera,
            args.fps,
        ):
            return 1
    except ApiUnreachable as exc:
        print(f"Cannot reach the API at {base_url}: {exc}", file=sys.stderr)
        return 2
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    delay_ms = output_delay_ms(args.fps, args.delay_ms)
    retries = max(0, args.retries)
    retry_backoff_ms = max(0, args.retry_backoff_ms)
    pacing = "as fast as possible" if delay_ms == 0 else f"{delay_ms:.1f} ms between frames"
    print(
        f"Replaying {len(frames)} frame(s) from {args.input} to {base_url} "
        f"({pacing}, retries={retries}, backoff={retry_backoff_ms} ms)."
    )

    stats = stream_frames(
        base_url,
        frames,
        api_key,
        delay_ms,
        retries,
        retry_backoff_ms,
    )
    print_summary(stats)
    return 0 if stats.failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
