"""Replay AI fight detections into the HORUS ingest endpoint.

The fight model writes one JSON object per line to a file such as
``fight_events.jsonl``. Each line is either a complete FightEvent payload or a
raw detector record with aliases such as ``track_ids``, ``boxes`` and
``bboxes``. This helper normalises every line and posts it to
``POST /api/v1/fights/ingest`` so persistence, review history and the live
fight WebSocket feed can be exercised without the real model running.

Usage (from the graduation-project folder, with the API already running):

    python scripts/stream_ai_fights.py
    python scripts/stream_ai_fights.py --input api/samples/fight_events.sample.jsonl
    python scripts/stream_ai_fights.py --interval 0.5
    python scripts/stream_ai_fights.py --ensure-cameras --api-key local-dev-key

Standard library only. The key is read from --api-key, then INGEST_API_KEY.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_INPUT = ROOT / "api" / "samples" / "fight_events.sample.jsonl"
INGEST_PATH = "/api/v1/fights/ingest"
CAMERAS_PATH = "/api/v1/cameras"
ALLOWED_SEVERITIES = ("low", "medium", "high", "critical")
EVENT_ALIASES = {
    "track_ids": "involved_track_ids",
    "boxes": "bounding_boxes",
    "bboxes": "bounding_boxes",
}
SEVERITY_THRESHOLDS = (
    (0.9, "critical"),
    (0.75, "high"),
    (0.5, "medium"),
)


class ApiUnreachable(Exception):
    pass


@dataclass
class ReplayStats:
    sent: int = 0
    accepted: int = 0
    duplicate: int = 0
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
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise ApiUnreachable(str(reason)) from exc


def request_with_retries(
    method: str,
    url: str,
    payload: Any | None,
    api_key: str | None,
    max_retries: int,
    backoff_base: float,
) -> tuple[int, Any]:
    attempt = 0
    while True:
        try:
            status, body = http_json(method, url, payload=payload, api_key=api_key)
        except ApiUnreachable as exc:
            reason = str(exc)
            if attempt >= max_retries:
                raise
        else:
            if status < 500 or attempt >= max_retries:
                return status, body
            reason = f"HTTP {status}"

        attempt += 1
        delay = max(0.0, backoff_base) * (2 ** (attempt - 1))
        print(
            f"  retry {attempt}/{max_retries} in {delay:.3f} s after {reason}",
            file=sys.stderr,
        )
        if delay > 0:
            time.sleep(delay)


def severity_from_confidence(confidence: Any) -> str:
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
        raise ValueError("confidence must be a number between 0 and 1")
    value = float(confidence)
    if value < 0.0 or value > 1.0:
        raise ValueError("confidence must be between 0 and 1")
    for threshold, severity in SEVERITY_THRESHOLDS:
        if value >= threshold:
            return severity
    return "low"


def box_from_coordinates(value: Any, index: int) -> dict[str, float]:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        raise ValueError(
            f"bounding box {index} must be [x1, y1, x2, y2] or an object"
        )
    return {
        "x1": float(value[0]),
        "y1": float(value[1]),
        "x2": float(value[2]),
        "y2": float(value[3]),
    }


def normalize_boxes(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        raise ValueError("bounding boxes must be a list")
    boxes: list[dict[str, Any]] = []
    for index, box in enumerate(value, start=1):
        if isinstance(box, dict) and "bbox" in box:
            converted = box_from_coordinates(box["bbox"], index)
            for key in ("track_id", "confidence"):
                if box.get(key) is not None:
                    converted[key] = box[key]
            boxes.append(converted)
        elif isinstance(box, dict):
            boxes.append(box)
        else:
            boxes.append(box_from_coordinates(box, index))
    return boxes


def normalize_track_ids(value: Any) -> list[Any]:
    if isinstance(value, (str, int)) and not isinstance(value, bool):
        return [value]
    if not isinstance(value, list):
        raise ValueError("involved track ids must be a list")
    return value


def generated_event_id(source: dict[str, Any], index: int) -> str:
    payload = json.dumps(
        source, sort_keys=True, separators=(",", ":"), default=str
    )
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
    camera = str(source.get("camera_id", "cam")).strip().lower()
    safe_camera = "".join(
        character if character.isalnum() or character in "-_" else "-"
        for character in camera
    )
    return f"fight-{safe_camera}-{digest}-{index}"


def normalize_event(raw: Any, index: int = 1) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError(f"event {index} must be a JSON object")

    source = dict(raw)
    event = dict(raw)

    for alias, target in EVENT_ALIASES.items():
        if alias in event:
            if target not in event:
                event[target] = event[alias]
            event.pop(alias)

    camera_id = event.get("camera_id")
    if not isinstance(camera_id, str) or not camera_id.strip():
        raise ValueError(f"event {index} has no camera_id")
    event["camera_id"] = camera_id.strip()

    if event.get("schema_version") is None:
        event["schema_version"] = "1.0"

    if event.get("timestamp") is None:
        event["timestamp"] = datetime.now(timezone.utc).isoformat()

    event_id = event.get("event_id")
    if event_id is None:
        event["event_id"] = generated_event_id(source, index)
    elif isinstance(event_id, str):
        event["event_id"] = event_id.strip()

    if "involved_track_ids" in event:
        event["involved_track_ids"] = normalize_track_ids(
            event["involved_track_ids"]
        )

    if "bounding_boxes" in event:
        event["bounding_boxes"] = normalize_boxes(event["bounding_boxes"])

    severity = event.get("severity")
    if severity is None or (isinstance(severity, str) and not severity.strip()):
        event["severity"] = severity_from_confidence(event.get("confidence"))
    elif isinstance(severity, str):
        event["severity"] = severity.strip().lower()
        if event["severity"] not in ALLOWED_SEVERITIES:
            raise ValueError(f"event {index} has invalid severity '{severity}'")

    return event


def read_events(path: Path) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    raw_lines = path.read_text(encoding="utf-8").splitlines()
    for line_number, line in enumerate(raw_lines, start=1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"line {line_number} is not valid JSON: {exc.msg}"
            ) from exc
        if not isinstance(event, dict):
            raise ValueError(f"line {line_number} must contain a JSON object")
        events.append(event)
    return events


def collect_camera_ids(events: list[dict[str, Any]]) -> list[str]:
    seen: list[str] = []
    for event in events:
        camera_id = event["camera_id"]
        if camera_id not in seen:
            seen.append(camera_id)
    return seen


def list_cameras(base_url: str, api_key: str | None) -> list[dict[str, Any]]:
    status, body = http_json("GET", f"{base_url}{CAMERAS_PATH}", api_key=api_key)
    if status != 200 or not isinstance(body, list):
        raise RuntimeError(
            f"could not read camera registry ({status}): {error_message(body)}"
        )
    return body


def register_camera(
    base_url: str,
    camera_id: str,
    api_key: str | None,
) -> str:
    payload = {
        "camera_id": camera_id,
        "name": f"AI Fight Replay {camera_id}",
        "zone": "Replay",
        "latitude": 30.0557,
        "longitude": 31.2786,
        "stream_path": f"replay-{camera_id.lower()}",
        "fps_target": 25.0,
        "is_active": True,
    }
    status, body = http_json(
        "POST", f"{base_url}{CAMERAS_PATH}", payload=payload, api_key=api_key
    )
    if status == 201:
        return "created"
    if status == 409:
        return "exists"
    raise RuntimeError(
        f"could not register camera '{camera_id}' ({status}): "
        f"{error_message(body)}"
    )


def ensure_cameras(
    base_url: str,
    camera_ids: list[str],
    api_key: str | None,
) -> None:
    existing = {
        camera.get("camera_id") for camera in list_cameras(base_url, api_key)
    }
    for camera_id in camera_ids:
        if camera_id in existing:
            print(f"Camera '{camera_id}' is registered.")
            continue
        result = register_camera(base_url, camera_id, api_key)
        print(f"Camera '{camera_id}': {result} via POST {CAMERAS_PATH}")


def stream_events(
    base_url: str,
    events: list[dict[str, Any]],
    api_key: str | None,
    interval: float,
    max_retries: int,
    backoff_base: float,
) -> ReplayStats:
    stats = ReplayStats()
    started = time.perf_counter()
    total = len(events)
    url = f"{base_url}{INGEST_PATH}"

    for index, event in enumerate(events, start=1):
        event_id = event.get("event_id")
        camera_id = event.get("camera_id")

        try:
            status, body = request_with_retries(
                "POST",
                url,
                payload=event,
                api_key=api_key,
                max_retries=max_retries,
                backoff_base=backoff_base,
            )
        except ApiUnreachable as exc:
            stats.sent += 1
            stats.failed += 1
            print(
                f"[{index:>4}/{total}] event_id={event_id} camera={camera_id} "
                f"-> connection error: {exc}",
                file=sys.stderr,
            )
            break

        stats.sent += 1
        duplicate = isinstance(body, dict) and body.get("duplicate") is True

        if status in (200, 201) and duplicate:
            stats.duplicate += 1
            print(
                f"[{index:>4}/{total}] event_id={event_id} camera={camera_id} "
                f"-> {status} duplicate"
            )
        elif status in (200, 201):
            stats.accepted += 1
            print(
                f"[{index:>4}/{total}] event_id={event_id} camera={camera_id} "
                f"-> {status} accepted"
            )
        else:
            stats.failed += 1
            print(
                f"[{index:>4}/{total}] event_id={event_id} camera={camera_id} "
                f"-> {status} {error_message(body)}",
                file=sys.stderr,
            )

        if interval > 0 and index < total:
            time.sleep(interval)

    stats.elapsed = time.perf_counter() - started
    return stats


def print_summary(stats: ReplayStats) -> None:
    throughput = stats.sent / stats.elapsed if stats.elapsed > 0 else 0.0
    print("")
    print("Fight replay summary")
    print(f"  events sent    : {stats.sent}")
    print(f"  accepted (201) : {stats.accepted}")
    print(f"  duplicate (200): {stats.duplicate}")
    print(f"  failed         : {stats.failed}")
    print(f"  elapsed        : {stats.elapsed:.2f} s")
    print(f"  throughput     : {throughput:.1f} events/s")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Replay a JSONL fight file into POST /api/v1/fights/ingest.",
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=DEFAULT_INPUT,
        help=(
            "JSONL file with one fight event per line "
            "(default: api/samples/fight_events.sample.jsonl)"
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
        "--interval",
        type=float,
        default=0.0,
        help="delay between events in seconds; 0 sends as fast as possible (default: 0)",
    )
    parser.add_argument(
        "--max-retries",
        type=int,
        default=3,
        help=(
            "retries per event after a transient connection error or HTTP 5xx "
            "(default: 3)"
        ),
    )
    parser.add_argument(
        "--backoff-base",
        type=float,
        default=0.5,
        help="exponential backoff base in seconds (default: 0.5)",
    )
    parser.add_argument(
        "--ensure-cameras",
        action="store_true",
        help="register missing cameras with POST /api/v1/cameras before streaming",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    base_url = args.base_url.rstrip("/")
    api_key = args.api_key or os.getenv("INGEST_API_KEY") or None

    try:
        raw_events = read_events(args.input)
    except (OSError, ValueError) as exc:
        print(f"Cannot read input: {exc}", file=sys.stderr)
        return 2

    if not raw_events:
        print(f"No fight events found in {args.input}.", file=sys.stderr)
        return 2

    try:
        events = [
            normalize_event(raw, index)
            for index, raw in enumerate(raw_events, start=1)
        ]
    except (ValueError, TypeError) as exc:
        print(f"Invalid input: {exc}", file=sys.stderr)
        return 2

    camera_ids = collect_camera_ids(events)

    if args.ensure_cameras:
        try:
            ensure_cameras(base_url, camera_ids, api_key)
        except ApiUnreachable as exc:
            print(f"Cannot reach the API at {base_url}: {exc}", file=sys.stderr)
            return 2
        except RuntimeError as exc:
            print(str(exc), file=sys.stderr)
            return 1

    interval = max(0.0, args.interval)
    max_retries = max(0, args.max_retries)
    backoff_base = max(0.0, args.backoff_base)
    pacing = (
        "as fast as possible"
        if interval == 0
        else f"{interval:.3f} s between events"
    )
    print(
        f"Replaying {len(events)} fight event(s) from {args.input} to {base_url} "
        f"({pacing}, retries={max_retries}, backoff={backoff_base} s)."
    )

    stats = stream_events(
        base_url,
        events,
        api_key,
        interval=interval,
        max_retries=max_retries,
        backoff_base=backoff_base,
    )
    print_summary(stats)
    return 0 if stats.failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
