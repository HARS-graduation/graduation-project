import math
from .fight_alert_logic import FightAlertLogic

class FinalFightAlertLogic(FightAlertLogic):
    def __init__(self, camera_id, override_enabled=True):
        super().__init__(camera_id, 0.70, confirmation_s=0, warmup_windows=3)
        self.override_enabled = override_enabled
        self.override_count = 0

    def update(self, timestamp_s, fight_score):
        t = float(timestamp_s)
        score = float(fight_score)

        if not math.isfinite(t) or t < 0 or not 0 <= score <= 1:
            raise ValueError("Invalid time or score")

        if self.last_time is not None:
            if not math.isclose(t-self.last_time, 1.0, rel_tol=0, abs_tol=1e-6):
                raise ValueError("Expected scores every 1 second")

        override = False

        if self.override_enabled and self.active is None and t < self.cooldown_until and len(self.scores) >= 3:
            low, a, b = list(self.scores)[-3:]
            override = low < self.threshold and min(a, b, score) >= 0.90 and a-low >= 0.20

        if override:
            self.cooldown_until = t

        event = super().update(t, score)

        if event is not None and event["event"] == "alert_started":
            event["cooldown_override"] = override
            self.override_count += int(override)

        return event
