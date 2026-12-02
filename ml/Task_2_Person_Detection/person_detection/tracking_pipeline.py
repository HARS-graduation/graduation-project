
from datetime import datetime, timezone, timedelta

from .video_source import VideoSource
from .detector import PersonDetector, DetectorConfig
from .integrated_tracker import IntegratedTracker
from .tracking_json import TrackingJSONFormatter


class TrackingPipeline:

    def __init__(
        self,
        tracker_yaml,
        schema_path,
        detector_config=None
    ):

        self.detector = PersonDetector(
            detector_config or DetectorConfig()
        )

        self.tracker = IntegratedTracker(
            tracker_yaml
        )

        self.formatter = TrackingJSONFormatter(
            schema_path
        )

    def run(
        self,
        source,
        camera_id="CAM-001",
        max_frames=None,
        recording_start=None
    ):

        self.tracker.reset()

        start_time = (
            recording_start
            or datetime.now(timezone.utc)
        )

        with VideoSource(
            source,
            camera_id=camera_id,
            frame_stride=1,
            max_width=None,
            max_frames=max_frames
        ) as video:

            for frame in video:

                detections = self.detector.detect(frame)

                tracks = self.tracker.update(
                    detections,
                    frame.image
                )

                if frame.wallclock_utc is not None:

                    timestamp = frame.wallclock_utc

                else:

                    frame_time = (
                        start_time
                        + timedelta(
                            milliseconds=frame.timestamp_ms
                        )
                    )

                    timestamp = frame_time.isoformat(
                        timespec="milliseconds"
                    ).replace("+00:00", "Z")

                payload = self.formatter.format_frame(
                    frame,
                    tracks,
                    timestamp
                )

                yield payload
