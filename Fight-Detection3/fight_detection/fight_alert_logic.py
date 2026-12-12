from collections import deque
import math

class FightAlertLogic:
    def __init__(self, camera_id, threshold, confirmation_s=2, warmup_windows=5):
        self.camera_id = camera_id
        self.threshold = float(threshold)
        self.confirmation_s = float(confirmation_s)
        self.warmup_windows = int(warmup_windows)
        if not 0 <= self.threshold <= 1:
            raise ValueError("Invalid threshold")
        if not math.isfinite(self.confirmation_s) or self.confirmation_s < 0:
            raise ValueError("Invalid confirmation duration")
        if not 3 <= self.warmup_windows <= 5:
            raise ValueError("Invalid warmup size")
        self.scores = deque(maxlen=5)
        self.last_time = None
        self.candidate_since = None
        self.candidate_peak = None
        self.active = None
        self.low_count = 0
        self.cooldown_until = -math.inf

    def update(self, timestamp_s, fight_score):
        t = float(timestamp_s)
        score = float(fight_score)
        if not math.isfinite(t) or t < 0 or not 0 <= score <= 1:
            raise ValueError("Invalid time or score")
        if self.last_time is not None:
            if not math.isclose(t-self.last_time, 1.0, rel_tol=0, abs_tol=1e-6):
                raise ValueError("Expected scores every 1 second")
        self.last_time = t
        self.scores.append(score)

        if self.active is not None:
            self.active["peak_score"] = max(self.active["peak_score"], score)
            self.low_count = self.low_count + 1 if score < self.threshold else 0
            if self.low_count >= 3:
                event = dict(self.active, event="alert_ended", end_s=t)
                self.active = None
                self.low_count = 0
                self.cooldown_until = t + 30
                return event
            return None

        if t < self.cooldown_until:
            self.candidate_since = None
            self.candidate_peak = None
            return None

        smoothed = len(self.scores) >= self.warmup_windows and sum(s >= self.threshold for s in self.scores) >= 3

        if not smoothed:
            self.candidate_since = None
            self.candidate_peak = None
            return None

        if self.candidate_since is None:
            self.candidate_since = t
            self.candidate_peak = max(self.scores)
        else:
            self.candidate_peak = max(self.candidate_peak, score)

        if t-self.candidate_since >= self.confirmation_s:
            self.active = dict(camera_id=self.camera_id, start_s=t, peak_score=self.candidate_peak)
            self.candidate_since = None
            self.candidate_peak = None
            self.low_count = int(score < self.threshold)
            return dict(self.active, event="alert_started", end_s=None)
        return None
