"""Reference alert rule engine used by the F6.2 model-behaviour harness.

F2.4 (the fight classifier) is not part of this repository yet. The harness
therefore runs recorded per-window scores through the F1.1 alert rules so the
evaluation method, thresholds and known limitations can be reviewed now, and
the real model output can be dropped in later without changing the harness.

Rules reproduced here (F1.1 defaults):
  - a score window is 0.5 s of video;
  - a fight starts after `min_consecutive` windows above the threshold;
  - a 10 s cooldown suppresses repeat events on the same camera.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Iterable, Mapping, Sequence


@dataclass(frozen=True)
class FightEvent:
    at_s: float
    score: float
    window_index: int

    def to_dict(self) -> dict:
        return asdict(self)


def scores_to_events(
    scores: Sequence[float],
    *,
    threshold: float,
    window_s: float = 0.5,
    min_consecutive: int = 3,
    cooldown_s: float = 10.0,
) -> list[FightEvent]:
    """Turn a per-window score series into fight events using F1.1 rules."""

    if not 0.0 <= threshold <= 1.0:
        raise ValueError("threshold must be between 0 and 1")
    if min_consecutive < 1:
        raise ValueError("min_consecutive must be at least 1")
    if window_s <= 0:
        raise ValueError("window_s must be positive")

    events: list[FightEvent] = []
    streak = 0
    last_event_end = float("-inf")

    for index, score in enumerate(scores):
        if score >= threshold:
            streak += 1
        else:
            streak = 0
            continue

        if streak < min_consecutive:
            continue

        start_s = (index - min_consecutive + 1) * window_s
        if start_s - last_event_end < cooldown_s:
            continue

        events.append(
            FightEvent(at_s=round(start_s, 3), score=round(score, 3), window_index=index)
        )
        last_event_end = start_s
        streak = 0

    return events


def match_events(
    events: Iterable[FightEvent],
    fights: Sequence[Sequence[float]],
    *,
    tolerance_s: float = 1.0,
) -> dict:
    """Match emitted events to ground-truth fight intervals.

    A hit needs the event start inside a fight interval expanded by the
    tolerance. Extra events are false positives; unmatched fights are misses.
    """

    remaining = [tuple(float(bound) for bound in fight) for fight in fights]
    hits: list[dict] = []
    false_positives: list[FightEvent] = []

    for event in events:
        matched = None
        for position, (start, end) in enumerate(remaining):
            if start - tolerance_s <= event.at_s <= end + tolerance_s:
                matched = position
                break
        if matched is None:
            false_positives.append(event)
        else:
            start, end = remaining.pop(matched)
            hits.append(
                {
                    "event": event.to_dict(),
                    "fight": [start, end],
                    "latency_s": round(event.at_s - start, 3),
                }
            )

    return {
        "hits": hits,
        "false_positives": [event.to_dict() for event in false_positives],
        "misses": [list(fight) for fight in remaining],
        "events": len(hits) + len(false_positives),
    }


def score_scenario(
    scenario: Mapping,
    *,
    threshold: float,
    window_s: float = 0.5,
    min_consecutive: int = 3,
    cooldown_s: float = 10.0,
    tolerance_s: float = 1.0,
) -> dict:
    scores = scenario.get("scores", [])
    events = scores_to_events(
        scores,
        threshold=threshold,
        window_s=window_s,
        min_consecutive=min_consecutive,
        cooldown_s=cooldown_s,
    )
    match = match_events(events, scenario.get("fights", []), tolerance_s=tolerance_s)
    expected = len(scenario.get("fights", []))
    detected = len(match["hits"])
    return {
        "id": scenario.get("id"),
        "name": scenario.get("name"),
        "kind": scenario.get("kind"),
        "expected_fights": expected,
        "detected": detected,
        "false_positives": len(match["false_positives"]),
        "misses": len(match["misses"]),
        "peak_score": max(scores) if scores else None,
        "events": match["events"],
        "details": match,
    }


def aggregate(results: Sequence[Mapping]) -> dict:
    expected = sum(item["expected_fights"] for item in results)
    detected = sum(item["detected"] for item in results)
    false_positives = sum(item["false_positives"] for item in results)
    misses = sum(item["misses"] for item in results)

    precision = detected / (detected + false_positives) if detected + false_positives else 1.0
    recall = detected / expected if expected else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0

    return {
        "scenarios": len(results),
        "expected_fights": expected,
        "detected": detected,
        "misses": misses,
        "false_positives": false_positives,
        "precision": round(precision, 3),
        "recall": round(recall, 3),
        "f1": round(f1, 3),
    }
