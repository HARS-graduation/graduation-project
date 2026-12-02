"""Minimal client for the HARS backend tracking API (Task 2.5).

Sends each tracking frame to ``POST /api/v1/tracking/ingest`` (Mohamed Gehad,
Tasks 4.1 / 4.2). Only the standard library is used, so the AI side needs no
extra dependency to talk to the backend.

Behaviour (matches the backend guide and its replay script):
- connection errors and HTTP 5xx are retried with a fixed back-off;
- HTTP 4xx is *not* retried: the frame itself is wrong (e.g. unknown camera,
  schema violation) and sending it again would fail the same way;
- ``X-API-Key`` is sent when an API key is given;
- ``ensure_camera`` registers the camera if the backend does not know it yet.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any, Optional, Tuple

INGEST_PATH = "/api/v1/tracking/ingest"
CAMERAS_PATH = "/api/v1/cameras"


class BackendError(RuntimeError):
    pass


class BackendClient:
    def __init__(self, base_url: str, api_key: Optional[str] = None, retries: int = 3,
                 backoff_s: float = 0.2, timeout_s: float = 10.0):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.retries = retries
        self.backoff_s = backoff_s
        self.timeout_s = timeout_s
        self.sent = 0
        self.failed = 0

    # ------------------------------------------------------------------ http
    def _request(self, method: str, path: str, payload: Any = None) -> Tuple[int, Any]:
        data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {"Accept": "application/json"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        if self.api_key:
            headers["X-API-Key"] = self.api_key
        req = urllib.request.Request(self.base_url + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                body = resp.read().decode("utf-8")
                return resp.status, (json.loads(body) if body else None)
        except urllib.error.HTTPError as e:  # 4xx / 5xx still carry a JSON body
            body = e.read().decode("utf-8", errors="replace")
            try:
                return e.code, json.loads(body)
            except ValueError:
                return e.code, body

    def _with_retries(self, method: str, path: str, payload: Any = None) -> Tuple[int, Any]:
        last_error: Optional[str] = None
        for attempt in range(self.retries + 1):
            try:
                status, body = self._request(method, path, payload)
                if status < 500:
                    return status, body
                last_error = f"HTTP {status}: {body}"
            except (urllib.error.URLError, ConnectionError, TimeoutError, OSError) as e:
                last_error = str(e)
            if attempt < self.retries:
                time.sleep(self.backoff_s)
        raise BackendError(f"{method} {path} failed after {self.retries + 1} attempts: {last_error}")

    # ------------------------------------------------------------------- API
    def health(self) -> Any:
        status, body = self._with_retries("GET", "/health")
        if status != 200:
            raise BackendError(f"backend not healthy ({status}): {body}")
        return body

    def ensure_camera(self, camera_id: str, fps_target: float = 25.0) -> str:
        """Register ``camera_id`` if missing. Returns 'created' or 'exists'."""
        payload = {
            "camera_id": camera_id, "name": f"AI pipeline {camera_id}", "zone": "AI pipeline",
            "latitude": 30.0557, "longitude": 31.2786, "stream_path": f"ai-{camera_id.lower()}",
            "fps_target": float(fps_target) if fps_target > 0 else 25.0, "is_active": True,
        }
        status, body = self._with_retries("POST", CAMERAS_PATH, payload)
        if status == 201:
            return "created"
        if status == 409:
            return "exists"
        raise BackendError(f"could not register camera {camera_id!r} ({status}): {body}")

    def send_frame(self, payload: dict) -> Any:
        """POST one ``TrackingFrameIngest`` payload. Raises ``BackendError`` on rejection."""
        status, body = self._with_retries("POST", INGEST_PATH, payload)
        if status in (200, 201):
            self.sent += 1
            return body
        self.failed += 1
        raise BackendError(f"frame {payload.get('frame_id')} rejected ({status}): {body}")
