
import pandas as pd

from .tracker_adapter import PersonTracker


class TrackLifecycleManager:

    def __init__(self, track_buffer=90):

        self.track_buffer = track_buffer
        self.tracks = {}
        self.events = []

    def log_event(self, frame_id, track_id, state):

        self.events.append({
            "frame": frame_id,
            "track_id": track_id,
            "state": state
        })

    def update(self, frame_id, current_tracks):

        current_ids = set(
            current_tracks["track_id"].astype(int)
        )

        for track_id in current_ids:

            if track_id not in self.tracks:

                self.tracks[track_id] = {
                    "state": "NEW",
                    "first_seen": frame_id,
                    "last_seen": frame_id,
                    "total_appearances": 1
                }

                self.log_event(
                    frame_id, track_id, "NEW"
                )

            else:

                track = self.tracks[track_id]

                if track["state"] == "REMOVED":

                    raise ValueError(
                        f"Removed ID reused: {track_id}"
                    )

                if track["state"] == "LOST":

                    self.log_event(
                        frame_id, track_id, "RECOVERED"
                    )

                if track["state"] != "ACTIVE":

                    self.log_event(
                        frame_id, track_id, "ACTIVE"
                    )

                track["state"] = "ACTIVE"
                track["last_seen"] = frame_id
                track["total_appearances"] += 1

        for track_id, track in self.tracks.items():

            if track_id in current_ids:
                continue

            if track["state"] == "REMOVED":
                continue

            missing_frames = (
                frame_id - track["last_seen"]
            )

            if missing_frames > self.track_buffer:

                track["state"] = "REMOVED"

                self.log_event(
                    frame_id, track_id, "REMOVED"
                )

            elif track["state"] != "LOST":

                track["state"] = "LOST"

                self.log_event(
                    frame_id, track_id, "LOST"
                )


class IntegratedTracker:

    def __init__(self, tracker_yaml):

        self.tracker = PersonTracker(tracker_yaml)

        self.lifecycle = TrackLifecycleManager(
            track_buffer=self.tracker.cfg.track_buffer
        )

    def update(self, detections, image):

        tracks = self.tracker.update(
            detections,
            image
        )

        current_tracks = pd.DataFrame({
            "track_id": [t.track_id for t in tracks]
        })

        self.lifecycle.update(
            detections.frame_id,
            current_tracks
        )

        return tracks

    def reset(self):

        self.tracker.reset()

        self.lifecycle = TrackLifecycleManager(
            track_buffer=self.tracker.cfg.track_buffer
        )
