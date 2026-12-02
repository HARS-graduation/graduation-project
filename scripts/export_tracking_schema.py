"""Export the tracking contract as a standalone JSON Schema document.

    python scripts/export_tracking_schema.py

The output is generated from the same Pydantic models the API uses, so the AI
and frontend teams can validate payloads without importing the backend.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.schemas import (
    TrackingFrameIngest,
    TrackingFrameOut,
    TrackingIngestResponse,
)

OUTPUT = ROOT / "api" / "tracking.schema.json"


class TrackingContract(BaseModel):
    ingest_request: TrackingFrameIngest
    ingest_response: TrackingIngestResponse
    latest_frame: TrackingFrameOut


ERROR_SCHEMA = {
    "title": "ErrorResponse",
    "type": "object",
    "properties": {
        "error": {
            "type": "object",
            "properties": {
                "code": {"type": "string"},
                "message": {"type": "string"},
                "details": {},
            },
            "required": ["code", "message"],
        }
    },
    "required": ["error"],
}


def main() -> None:
    schema = TrackingContract.model_json_schema(ref_template="#/$defs/{model}")
    defs = schema["$defs"]
    defs["ErrorResponse"] = ERROR_SCHEMA

    document = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://horus.local/api/tracking.schema.json",
        "title": "HORUS Tracking Data API Contract",
        "description": (
            "Single-camera and cross-camera person tracking (FR-09, FR-10). "
            "Appearance only: no facial recognition and no biometric data."
        ),
        "type": "object",
        "properties": {
            "ingest_request": {"$ref": "#/$defs/TrackingFrameIngest"},
            "ingest_response": {"$ref": "#/$defs/TrackingIngestResponse"},
            "latest_frame": {"$ref": "#/$defs/TrackingFrameOut"},
            "error": {"$ref": "#/$defs/ErrorResponse"},
        },
        "required": ["ingest_request", "ingest_response", "latest_frame"],
        "x-endpoints": {
            "ingest": {
                "method": "POST",
                "path": "/api/v1/tracking/ingest",
                "auth": "X-API-Key when INGEST_API_KEY is configured",
                "request": "#/$defs/TrackingFrameIngest",
                "response_201": "#/$defs/TrackingIngestResponse",
                "errors": {
                    "401": "invalid_api_key",
                    "404": "unknown_camera",
                    "422": "validation_error",
                    "503": "database_unavailable",
                },
            },
            "latest": {
                "method": "GET",
                "path": "/api/v1/tracking/{camera_id}/latest",
                "response_200": "#/$defs/TrackingFrameOut",
                "errors": {
                    "404": "unknown_camera or tracking_not_found",
                    "503": "database_unavailable",
                },
            },
            "websocket": {
                "protocol": "WebSocket",
                "path": "/api/v1/ws/tracking/{camera_id}",
                "initial_message": "#/$defs/TrackingFrameOut",
                "message": "#/$defs/TrackingFrameOut",
                "client_messages": {
                    "ping": {
                        "case_insensitive": True,
                        "trimmed": True,
                        "reply": {"type": "pong"},
                    },
                    "unsupported": {
                        "reply": {
                            "error": {
                                "code": "unsupported_message",
                                "message": (
                                    "Send 'ping' for heartbeat; "
                                    "tracking frames are server-pushed."
                                ),
                            }
                        }
                    },
                },
                "reconnect": (
                    "A new connection receives the latest cached "
                    "TrackingFrameOut immediately when one exists."
                ),
                "close_codes": {
                    "1000": "normal closure",
                    "4404": "unknown_camera",
                },
            },
        },
        "$defs": defs,
    }

    OUTPUT.write_text(
        json.dumps(document, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"wrote {OUTPUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
