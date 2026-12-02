
import json
import math

from datetime import datetime
from jsonschema import (
    Draft202012Validator,
    FormatChecker
)


class TrackingJSONFormatter:

    def __init__(self, schema_path):

        with open(schema_path, "r") as file:
            schema = json.load(file)

        ingest_schema = {
            "$schema": schema["$schema"],
            "$defs": schema["$defs"],
            "$ref": "#/$defs/TrackingFrameIngest"
        }

        self.validator = Draft202012Validator(
            ingest_schema,
            format_checker=FormatChecker()
        )

    def format_frame(self, frame, tracks, timestamp):

        parsed_time = datetime.fromisoformat(
            timestamp.replace("Z", "+00:00")
        )

        if parsed_time.utcoffset() is None:
            raise ValueError("Timestamp requires timezone")

        people = []

        for track in tracks:

            x1 = float(track.x)
            y1 = float(track.y)
            x2 = x1 + float(track.width)
            y2 = y1 + float(track.height)

            bbox = [
                round(x1, 3),
                round(y1, 3),
                round(x2, 3),
                round(y2, 3)
            ]

            if not all(math.isfinite(v) for v in bbox):
                raise ValueError("Invalid coordinates")

            x1, y1, x2, y2 = bbox

            if not (
                0 <= x1 < x2 <= frame.width
                and 0 <= y1 < y2 <= frame.height
            ):
                raise ValueError("Invalid bounding box")

            confidence = float(track.confidence)

            if not 0 <= confidence <= 1:
                raise ValueError("Invalid confidence")

            people.append({
                "track_id": int(track.track_id),
                "global_id": None,
                "bbox": bbox,
                "confidence": round(confidence, 3),
                "class_name": "person"
            })

        ids = [person["track_id"] for person in people]

        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate track IDs")

        if any(tid <= 0 for tid in ids):
            raise ValueError("Invalid track ID")

        payload = {
            "camera_id": frame.camera_id,
            "timestamp": timestamp,
            "frame_id": int(frame.frame_id),
            "frame_width": int(frame.width),
            "frame_height": int(frame.height),
            "tracks": people
        }

        self.validator.validate(payload)

        return payload
