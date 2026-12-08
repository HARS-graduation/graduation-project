"""Run every fight-detection QA suite and write a single summary.

Usage (from the repository root):

    python qa/fight-detection/tools/run_all.py

Exit code is non-zero when a suite fails. The E2E and model suites are expected
to report dependency gaps; those are shown in the summary but do not count as
suite failures unless their own assertions fail.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
QA = ROOT / "qa" / "fight-detection"
RESULTS = QA / "results"
NODE_TESTS = sorted(str(path) for path in (QA / "tests").glob("*.test.js"))


def run(name: str, command: list[str], cwd: Path, timeout: int) -> dict:
    started = time.time()
    try:
        completed = subprocess.run(
            command,
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        output = (completed.stdout or "") + (completed.stderr or "")
        status = "pass" if completed.returncode == 0 else "fail"
        code = completed.returncode
    except subprocess.TimeoutExpired as error:
        output = f"timed out after {timeout}s\n{error}"
        status = "fail"
        code = -1
    return {
        "name": name,
        "command": " ".join(command),
        "status": status,
        "exit_code": code,
        "duration_s": round(time.time() - started, 1),
        "tail": "\n".join(output.strip().splitlines()[-12:]),
    }


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def main() -> int:
    RESULTS.mkdir(parents=True, exist_ok=True)
    suites = [
        run(
            "javascript-unit",
            ["node", "--test", *NODE_TESTS],
            ROOT,
            180,
        ),
        run(
            "python-api-and-rules",
            [sys.executable, "-m", "pytest", "qa/fight-detection/tests", "-q"],
            ROOT,
            240,
        ),
        run(
            "browser-ui",
            [sys.executable, "qa/fight-detection/tools/run_ui_tests.py"],
            ROOT,
            300,
        ),
        run(
            "end-to-end-latency",
            [sys.executable, "qa/fight-detection/tools/run_e2e_latency.py"],
            ROOT,
            300,
        ),
        run(
            "model-behaviour",
            [sys.executable, "qa/fight-detection/model-behavior/evaluate.py"],
            ROOT,
            180,
        ),
    ]

    ui = read_json(RESULTS / "ui-results.json") or {}
    e2e = read_json(RESULTS / "e2e-latency.json") or {}
    model = read_json(RESULTS / "model-behavior.json") or {}

    failed = [suite for suite in suites if suite["status"] == "fail"]
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "suites": suites,
        "ui": {
            "total": ui.get("total"),
            "passed": ui.get("passed"),
            "failed": ui.get("failed"),
        },
        "e2e": {
            "verdict": e2e.get("verdict"),
            "ingest_to_screen_ms": e2e.get("ingest_to_screen_ms"),
            "decision_ms": e2e.get("decision_ms"),
            "channel": e2e.get("channel"),
            "checks": e2e.get("checks"),
        },
        "model": {
            "status": (model.get("dependency") or {}).get("status"),
            "aggregate": (model.get("standard") or {}).get("aggregate"),
        },
        "verdict": "pass" if not failed else "fail",
    }
    (RESULTS / "summary.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")

    lines = [
        "# Fight detection QA summary",
        "",
        f"Generated {payload['generated_at']}.",
        "",
        "| Suite | Status | Time | Tail |",
        "| --- | --- | --- | --- |",
    ]
    for suite in suites:
        tail = suite["tail"].replace("|", "\\|").replace("\n", "<br>")
        lines.append(
            f"| {suite['name']} | {suite['status'].upper()} | {suite['duration_s']} s | {tail} |"
        )
    if payload["ui"]["total"]:
        lines += [
            "",
            f"Browser UI: {payload['ui']['passed']}/{payload['ui']['total']} checks passed.",
        ]
    if payload["e2e"]["verdict"]:
        checks = payload["e2e"]["checks"] or {}
        lines += [
            "",
            f"End to end: {payload['e2e']['verdict'].upper()} "
            f"({payload['e2e']['channel']}), ingest-to-screen "
            f"{payload['e2e']['ingest_to_screen_ms']} ms, decision "
            f"{payload['e2e']['decision_ms']} ms.",
            "",
            "| E2E check | Result |",
            "| --- | --- |",
        ]
        for key, value in checks.items():
            lines.append(f"| {key} | {'pass' if value else 'not met (dependency)'} |")
    if payload["model"]["aggregate"]:
        agg = payload["model"]["aggregate"]
        lines += [
            "",
            f"Model harness: {payload['model']['status']}, precision {agg['precision']}, "
            f"recall {agg['recall']}, F1 {agg['f1']} on illustrative scores.",
        ]
    lines += [
        "",
        f"**Suite verdict:** {payload['verdict'].upper()}",
        "",
    ]
    (RESULTS / "summary.md").write_text("\n".join(lines), encoding="utf-8")

    for suite in suites:
        print(f"{suite['status'].upper():4}  {suite['name']:<22} {suite['duration_s']:>6} s")
    print(f"\nwrote {RESULTS / 'summary.md'}")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
