"""Unit tests for the F6.2 alert-rule engine."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

MODULE_PATH = (
    Path(__file__).resolve().parents[1] / "model-behavior" / "rule_engine.py"
)
spec = importlib.util.spec_from_file_location("rule_engine", MODULE_PATH)
engine = importlib.util.module_from_spec(spec)
sys.modules["rule_engine"] = engine
spec.loader.exec_module(engine)


def test_three_consecutive_windows_raise_one_event():
    events = engine.scores_to_events([0.4, 0.7, 0.8, 0.75, 0.2], threshold=0.65)
    assert len(events) == 1
    assert events[0].at_s == 0.5
    assert events[0].window_index == 3


def test_a_single_spike_does_not_raise_an_event():
    events = engine.scores_to_events([0.2, 0.9, 0.2, 0.2], threshold=0.65)
    assert events == []


def test_a_break_resets_the_streak():
    events = engine.scores_to_events(
        [0.7, 0.8, 0.1, 0.7, 0.8, 0.9, 0.2], threshold=0.65
    )
    assert len(events) == 1
    assert events[0].at_s == 1.5


def test_cooldown_suppresses_the_second_fight():
    scores = [0.8] * 6 + [0.1] * 4 + [0.8] * 4
    events = engine.scores_to_events(scores, threshold=0.65, cooldown_s=10.0)
    assert len(events) == 1


def test_cooldown_can_be_disabled():
    scores = [0.8] * 6 + [0.1] * 4 + [0.8] * 4
    events = engine.scores_to_events(scores, threshold=0.65, cooldown_s=0.0)
    # With no cooldown, each block of three high windows re-triggers.
    assert len(events) == 3
    assert [event.at_s for event in events] == [0.0, 1.5, 5.0]


def test_invalid_settings_are_rejected():
    with pytest.raises(ValueError):
        engine.scores_to_events([0.8], threshold=1.5)
    with pytest.raises(ValueError):
        engine.scores_to_events([0.8], threshold=0.5, min_consecutive=0)
    with pytest.raises(ValueError):
        engine.scores_to_events([0.8], threshold=0.5, window_s=0)


def test_match_events_reports_hits_false_positives_and_misses():
    events = [
        engine.FightEvent(at_s=3.0, score=0.9, window_index=6),
        engine.FightEvent(at_s=15.0, score=0.8, window_index=30),
    ]
    match = engine.match_events(events, [[3.0, 7.0], [20.0, 24.0]], tolerance_s=1.0)
    assert len(match["hits"]) == 1
    assert match["hits"][0]["latency_s"] == 0.0
    assert len(match["false_positives"]) == 1
    assert match["misses"] == [[20.0, 24.0]]


def test_tolerance_admits_a_slightly_late_event():
    events = [engine.FightEvent(at_s=8.0, score=0.9, window_index=16)]
    match = engine.match_events(events, [[3.0, 7.5]], tolerance_s=1.0)
    assert len(match["hits"]) == 1


def test_aggregate_scores_precision_recall_and_f1():
    results = [
        {"expected_fights": 2, "detected": 2, "false_positives": 0, "misses": 0},
        {"expected_fights": 1, "detected": 0, "false_positives": 1, "misses": 1},
    ]
    agg = engine.aggregate(results)
    assert agg["expected_fights"] == 3
    assert agg["detected"] == 2
    assert agg["precision"] == pytest.approx(2 / 3, abs=0.001)
    assert agg["recall"] == pytest.approx(2 / 3, abs=0.001)
    assert agg["f1"] == pytest.approx(2 / 3, abs=0.001)

