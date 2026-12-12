
import json

from datetime import datetime

from jsonschema import (
    Draft202012Validator,
    FormatChecker
)


class FightEventValidator:

    def __init__(self, schema_path):

        with open(schema_path, "r") as file:
            schema = json.load(file)

        event_schema = {
            "$schema": schema["$schema"],
            "$defs": schema["$defs"],
            "$ref": "#/$defs/FightEvent"
        }

        Draft202012Validator.check_schema(
            event_schema
        )

        self.validator = Draft202012Validator(
            event_schema,
            format_checker=FormatChecker()
        )

    def validate(self, event):

        json.dumps(event, allow_nan=False)

        self.validator.validate(event)


        for box in event.get("bounding_boxes", []):

            if not (
                box["x2"] > box["x1"]
                and box["y2"] > box["y1"]
            ):
                raise ValueError("Invalid bounding box")


        start = event.get("start_time")
        end = event.get("end_time")

        if start is not None and end is not None:

            start_dt = datetime.fromisoformat(
                start.replace("Z", "+00:00")
            )

            end_dt = datetime.fromisoformat(
                end.replace("Z", "+00:00")
            )

            if end_dt < start_dt:
                raise ValueError(
                    "End time is before start time"
                )

        return True