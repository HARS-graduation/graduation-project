# Fight Detection QA

Test evidence for Mohamed Ezzat's F6.2 - F6.5 tasks, paired with the
`frontend/fight-alert-console/` package.

## Prerequisites

- Python 3.11 with `fastapi`, `uvicorn`, `httpx`, `pytest`, `selenium`, `Pillow`.
- Node 20 or newer (uses `node:test`).
- Chrome or Edge (Selenium Manager resolves the driver).

## Layout

```
tests/fight-model.test.js        pure alert model, sensitivity, merge, timeline
tests/fight-api.test.js          REST adapter, retries, timeout, push and polling
tests/fight-overlay.test.js      letterbox fit, boxes, connector, hit test
tests/mock-data.test.js          seed contract, filters, decisions, live stream
tests/test_fight_event_api.py    real FastAPI fight event API, 2 strict xfail gaps
tests/test_rule_engine.py        F6.2 alert-rule engine
model-behavior/scenarios.json    illustrative score replays and ground truth
model-behavior/rule_engine.py    threshold, persistence, cooldown, matching
model-behavior/evaluate.py       threshold sweep and markdown report
tools/run_ui_tests.py            14 headless Chrome UI checks
tools/run_e2e_latency.py         real backend + console latency test
tools/capture_screens.py         design and evidence screenshots
results/                         machine-readable results and logs
evidence/                        screenshots from actual runs
```

## Run everything

```powershell
# from the repository root
node --test qa/fight-detection/tests/*.test.js
python -m pytest qa/fight-detection/tests -q
python qa/fight-detection/tools/run_ui_tests.py
python qa/fight-detection/tools/run_e2e_latency.py
python qa/fight-detection/model-behavior/evaluate.py
```

Or run the orchestrator, which executes all five and writes
`results/summary.md` and `results/summary.json`:

```powershell
python qa/fight-detection/tools/run_all.py
```

## Current result

| Suite | Result |
| --- | --- |
| JavaScript unit tests | 32 passed, 0 failed |
| Python API and rule tests | 23 passed, 2 xfailed (documented contract gaps) |
| Browser UI checks | 14 passed, 0 failed |
| End-to-end latency | pass in polling mode; see dependency gaps below |
| Model behaviour harness | runs, marked dependency-blocked on F2.4 |

## Dependency gaps

These are tracked in `BUG-REPORT.md` and are not hidden by the suite:

- F3.1/F4.1: `AlertCreate` rejects `track_ids` and `score` with HTTP 400.
- F4.4: `/api/v1/ws/alerts` does not exist; the handshake returns 403.
- F2.4: no fight classifier or model output in the repository, so F6.2 cannot
  produce real accuracy figures yet.

The two Python xfails fail loudly if the backend starts accepting the target
fields, so the suite must be updated when the contract lands.
