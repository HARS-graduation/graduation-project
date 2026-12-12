
from .fight_event_validator import FightEventValidator


class FightEventFormatter:

    def __init__(self, schema_path):

        self.validator = FightEventValidator(
            schema_path
        )

    def format_event(
        self,
        event_id,
        camera_id,
        timestamp,
        confidence,
        severity,
        start_time=None,
        end_time=None,
        frame_id=None,
        status="active",
        involved_track_ids=None,
        bounding_boxes=None,
        clip_url=None,
        snapshot_url=None,
        metadata=None
    ):

        event = {
            "schema_version": "1.0",
            "event_id": event_id,
            "camera_id": camera_id,
            "timestamp": timestamp,
            "start_time": start_time,
            "end_time": end_time,
            "frame_id": frame_id,
            "confidence": confidence,
            "severity": severity,
            "status": status,
            "involved_track_ids": (
                involved_track_ids
                if involved_track_ids is not None
                else []
            ),
            "bounding_boxes": (
                bounding_boxes
                if bounding_boxes is not None
                else []
            ),
            "clip_url": clip_url,
            "snapshot_url": snapshot_url,
            "metadata": metadata
        }

        self.validator.validate(event)

        return event