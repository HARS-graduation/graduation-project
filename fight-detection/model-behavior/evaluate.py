"""F6.2 - Fight model behaviour harness.

Runs the recorded score series in scenarios.json through the F1.1 alert rules
and reports per-scenario and aggregate behaviour across a threshold sweep.

Status: the F2.4 fight classifier is not in this repository, so the numbers are
a review of the evaluation method and the alert rules, not model acceptance.
Replace scenarios.json scores with real model output when F2.4 lands and the
same harness produces the acceptance evidence.

Usage (from the repository root):

    python qa/fight-detection/model-behavior/evaluate.py
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from rule_engine import aggregate, score_scenario

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
DEFAULT_SCENARIOS = HERE / "scenarios.json"
RESULTS_DIR = ROOT / "qa" / "fight-detection" / "results"

THRESHOLDS = [round(0.40 + 0.05 * step, 2) for step in range(11)]


def load_scenarios(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def evaluate(config: dict, threshold: float) -> dict:
    results = [
        score_scenario(
            scenario,
            threshold=threshold,
            window_s=config.get("window_s", 0.5),
        )
        for scenario in config["scenarios"]
    ]
    return {"threshold": threshold, "aggregate": aggregate(results), "results": results}


def markdown(payload: dict) -> str:
    lines = [
        "# F6.2 - fight model behaviour results",
        "",
        f"Generated {payload['generated_at']} from `qa/fight-detection/model-behavior/scenarios.json`.",
        "",
        "> Status: **dependency-blocked**. The F2.4 fight classifier is not in this",
        "> repository yet. The scores below are illustrative replays used to prove the",
        "> harness and the F1.1 alert rules. They are not model acceptance evidence.",
        "",
        "## Rule under test",
        "",
        f"- window: {payload['window_s']} s",
        "- a fight needs 3 consecutive windows above the threshold",
        "- 10 s cooldown per camera",
        "- an event counts as a hit when it starts inside the fight window ± 1 s",
        "",
        "## Threshold sweep",
        "",
        "| Threshold | Precision | Recall | F1 | Detected | Misses | False alarms |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for sweep in payload["sweeps"]:
        agg = sweep["aggregate"]
        lines.append(
            f"| {sweep['threshold']:.2f} | {agg['precision']:.2f} | {agg['recall']:.2f} | "
            f"{agg['f1']:.2f} | {agg['detected']}/{agg['expected_fights']} | "
            f"{agg['misses']} | {agg['false_positives']} |"
        )

    lines += [
        "",
        f"## Per scenario at the standard threshold ({payload['standard_threshold']:.2f})",
        "",
        "| Scenario | Kind | Expected | Detected | False alarms | Misses | Peak score |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in payload["standard"]["results"]:
        peak = "--" if row["peak_score"] is None else f"{row['peak_score']:.2f}"
        lines.append(
            f"| {row['name']} | {row['kind']} | {row['expected_fights']} | "
            f"{row['detected']} | {row['false_positives']} | {row['misses']} | {peak} |"
        )

    lines += [
        "",
        "## Interpreted limitations",
        "",
        "- `Two persons hugging` and `Basketball rebound` are deliberate false-alarm",
        "  traps. A motion/pose baseline will alarm on close contact and sustained",
        "  sports movement; the UI must make dismissal fast and the threshold visible.",
        "- `Short scuffle` models a fight shorter than the 1.5 s persistence window.",
        "  This is reported as a miss by design, so the persistence rule stays honest.",
        "- `Two fights inside the cooldown` is expected to collapse into one event.",
        "  The second fight is suppressed by the 10 s cooldown and must be reviewed",
        "  with F1.1 before acceptance.",
        "- `Camera shake` is a single-window spike and should not raise an event once",
        "  three consecutive windows are required.",
        "",
        "## What is still required for acceptance",
        "",
        "1. F2.4 provides a trained classifier and its per-window scores.",
        "2. Replace the illustrative series with real clips and model output.",
        "3. Re-run this harness unchanged and archive the JSON plus clip hashes.",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenarios", type=Path, default=DEFAULT_SCENARIOS)
    parser.add_argument("--out", type=Path, default=RESULTS_DIR / "model-behavior.json")
    parser.add_argument("--markdown", type=Path, default=RESULTS_DIR / "model-behavior.md")
    parser.add_argument("--standard-threshold", type=float, default=0.65)
    args = parser.parse_args()

    config = load_scenarios(args.scenarios)
    payload = {
        "suite": "fight-model-behaviour",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "window_s": config.get("window_s", 0.5),
        "dependency": {
            "task": "F2.4 fight classifier",
            "status": "blocked",
            "note": config.get("note", ""),
        },
        "standard_threshold": args.standard_threshold,
        "standard": evaluate(config, args.standard_threshold),
        "sweeps": [evaluate(config, threshold) for threshold in THRESHOLDS],
    }

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    args.markdown.write_text(markdown(payload), encoding="utf-8")

    standard = payload["standard"]["aggregate"]
    print(
        f"F6.2 harness (dependency-blocked, illustrative scores): "
        f"precision {standard['precision']:.2f}, recall {standard['recall']:.2f}, "
        f"F1 {standard['f1']:.2f} at threshold {args.standard_threshold:.2f}"
    )
    print(f"wrote {args.out.relative_to(ROOT)} and {args.markdown.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
