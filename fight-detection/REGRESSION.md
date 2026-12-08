# Fight Detection - Regression Test Record

**Owner:** Mohamed Ezzat
**Date:** 2026-12-08
**Build:** `frontend/fight-alert-console/` plus `qa/fight-detection/`
**Verdict:** automated suites green; four dependency defects remain open.

## 1. Environment

| Item | Value |
| --- | --- |
| OS | Windows 11 |
| Python | 3.11.9 |
| Backend | FastAPI 0.165.2, uvicorn, SQLite |
| Node | 24 |
| Browser | Chrome 131 headless, Selenium 4.44.0 |
| Console | Chromium, vanilla JavaScript, no build step |

## 2. Suites and results

| Suite | Command | Result | Runtime |
| --- | --- | --- | --- |
| JavaScript unit | `node --test qa/fight-detection/tests/*.test.js` | 32 passed, 0 failed | ~0.5 s |
| Python API and rules | `python -m pytest qa/fight-detection/tests -q` | 23 passed, 2 xfailed | ~1.7 s |
| Browser UI | `python qa/fight-detection/tools/run_ui_tests.py` | 14 passed, 0 failed | ~5 s |
| End-to-end latency | `python qa/fight-detection/tools/run_e2e_latency.py` | pass, polling mode | ~7 s |
| Model behaviour | `python qa/fight-detection/model-behavior/evaluate.py` | runs, dependency-blocked | ~0.1 s |
| Orchestrator | `python qa/fight-detection/tools/run_all.py` | all suites pass | ~15 s |

All commands run from the repository root. The orchestrator writes
`qa/fight-detection/results/summary.md` and `summary.json`.

The two Python xfails are intentional and strict: they fail if the backend starts
accepting `track_ids` or `score`, which forces the suite to be updated when
FD-BUG-01 and FD-BUG-02 are fixed.

## 3. Test matrix

### F5.1 - UI design

| Check | Evidence | Result |
| --- | --- | --- |
| Layout, camera rail, viewer, timeline, alert list render together | UI-01, UI-14, `frontend/fight-alert-console/docs/console-mock.png` | Pass |
| Responsive collapse at 760 px | UI-14 | Pass |
| Reduced motion CSS present | `assets/styles.css` media query | Pass |
| Visual severity and legend | Screenshot review | Pass |

### F5.2 - Alert panel and timeline

| Check | Evidence | Result |
| --- | --- | --- |
| Loaded, visible and hidden counts | UI-01, UI-04, UI-05 | Pass |
| Camera, status and search filters | UI-06, UI-07 | Pass |
| Timeline groups, new counts, selection sync | UI-03 | Pass |
| Confirm decision updates card, detail and buttons | UI-08 | Pass |
| Dismissed alert is locked | UI-13 | Pass |
| One-way transition returns 409 | `test_status_transition_is_one_way` | Pass |
| Concurrent 409 recovery path | Adapter and app code review; API 409 test | Pass |
| Keyboard next/previous | UI-10 | Pass |

### F5.3 - Highlight overlay

| Check | Evidence | Result |
| --- | --- | --- |
| Letterbox fit at multiple aspect ratios | `fight-overlay.test.js` | Pass |
| xyxy scaling and box rendering | Overlay tests, UI-02 | Pass |
| Involved vs bystander styling and connector | UI-02, `console-overlay.png` | Pass |
| Invalid boxes skipped and counted | Overlay test, `invalidCount` assertion | Pass |
| Multi-person live API | Blocked by FD-BUG-01 | Partial |

### F5.4 - Backend integration and live display

| Check | Evidence | Result |
| --- | --- | --- |
| Real alerts API drives the console | E2E run | Pass |
| Ingest to screen under 3 s | E2E, latest 104.3 ms at 500 ms polling | Pass |
| Decision under 1 s | E2E, latest 30.8 ms | Pass |
| Latency, channel and last-sync shown | E2E screenshot | Pass |
| Push upgrade path | Unit tests with fake socket | Pass |
| Real push endpoint | 403, FD-BUG-03 | Blocked |
| Offline and timeout states | UI-11, UI-12 | Pass |
| Camera registry fetched live | E2E screenshot, 4 cameras | Pass |

### F5.5 - Sensitivity and error handling

| Check | Evidence | Result |
| --- | --- | --- |
| Threshold mapping and clamping | `fight-model.test.js` | Pass |
| Presets and persistence | UI-04, UI-05, code review | Pass |
| Hidden-count feedback | UI-04, UI-05 | Pass |
| Offline, timeout, 401/404/500, contract errors defined | `describeError`, UI-11, UI-12 | Pass |
| Stale-data watchdog | Code review; threshold is max(15 s, 4 polls) | Pass |
| Reduced motion | CSS media query | Pass |

### F6.2 - Model behaviour

| Check | Evidence | Result |
| --- | --- | --- |
| Threshold, persistence, cooldown, matching rules | 9 rule-engine tests | Pass |
| Threshold sweep report | `results/model-behavior.md` | Pass |
| Real model precision/recall/F1 | No model artifact | Blocked (FD-BUG-04) |
| False-alarm traps and missed-fight scenarios defined | `scenarios.json` | Pass |

### F6.3 - Backend event API and frontend alert testing

| Check | Evidence | Result |
| --- | --- | --- |
| Fight event round trip and camera enrichment | `test_fight_event_round_trip` | Pass |
| Idempotent duplicate event IDs | `test_duplicate_event_id_is_idempotent` | Pass |
| Unknown camera and validation errors | API tests | Pass |
| Timestamp normalisation and future-clock guard | API tests | Pass |
| Filters, pagination, newest-first | API tests | Pass |
| Status transitions and 404 | API tests | Pass |
| CORS for the console origin | `test_cors_allows_the_console_origin` | Pass |
| API key enforcement | `test_ingest_key_can_be_enforced` | Pass |
| `track_ids` and `score` acceptance | Strict xfail, FD-BUG-01/02 | Known gap |
| Frontend adapter contract, retries, polling | 10 JS adapter tests | Pass |
| Mock data contract and decisions | 5 mock tests | Pass |

### F6.4 - End-to-end and latency

| Measure | Latest run | Budget | Result |
| --- | --- | --- | --- |
| REST ingest | 23.9 ms | informal < 250 ms | Pass |
| REST read | 7.1 ms | informal < 250 ms | Pass |
| Ingest to alert card | 104.3 ms | < 3000 ms | Pass |
| Operator confirm round trip | 30.8 ms | < 1000 ms | Pass |
| Decision persisted with operator | confirmed by `M. Ezzat` | required | Pass |
| Push endpoint | handshake error | should open | Blocked by FD-BUG-03 |

The screen latency is measured with a 500 ms poll interval to make the fallback
visible. At the default 3 s interval the worst case is ~3 s, which still fits
the 3 s budget only at the boundary; this is why F4.4 push remains important.

### F6.5 - Bugs, regression, acceptance

| Check | Evidence | Result |
| --- | --- | --- |
| Defects recorded with repro and evidence | `BUG-REPORT.md` | Pass |
| Resolved defects have regression checks | Section 5 below | Pass |
| Full suite reruns cleanly | `run_all.py` | Pass |
| Acceptance signed with blockers | `ACCEPTANCE.md` | Pass |

## 4. Passing counts over the last three runs

| Run | Node | Pytest | UI | E2E | Model |
| --- | --- | --- | --- | --- | --- |
| 1 | 32 | 23 + 2 xfail | 14 | pass | blocked |
| 2 | 32 | 23 + 2 xfail | 14 | pass | blocked |
| 3 | 32 | 23 + 2 xfail | 14 | pass | blocked |

No flakes were observed. The E2E suite rejects a busy port and the UI suite uses
explicit waits rather than fixed sleeps for assertions.

## 5. Resolved defects and their regression checks

| Fix | Regression |
| --- | --- |
| FD-FIX-01 live mode kept the `MOCK FEED` badge | UI-12 and E2E screenshot |
| FD-FIX-02 poll label rounded 500 ms to 1 s | E2E `channel_note` and connection card |
| FD-FIX-03 camera rail only showed cameras with alerts | E2E screenshot shows 4 registered cameras |
| FD-FIX-04 viewer title ignored the selected alert camera | E2E shows Lab Block / CAM-003 |
| FD-FIX-05 keyboard handler threw on non-element targets | UI-10 |
| FD-FIX-06 fractional frame index broke playback | UI-01, UI-02 |
| FD-FIX-07 simulated live event sorted below the seed | UI-09 |
| FD-FIX-08 sensitivity-100 expectation ignored the 0.4 floor | UI-05 |

## 6. Regression rules for the next change

1. Run `python qa/fight-detection/tools/run_all.py` before every merge.
2. Any change to `AlertCreate`, `AlertOut` or the alert routes must update the
   strict xfails; do not delete them without confirming the new behaviour.
3. Any change to the console logic must keep the pure modules
   (`fight-model.js`, `fight-overlay.js`, `fight-api.js`) browser- and Node-safe.
4. When F4.4 lands, add a real socket test against the backend and remove the
   `push_endpoint_available` expectation from the E2E "dependency" column.
5. When F2.4 lands, replace `scenarios.json` scores with model output and archive
   the clip hashes with the results.

## 7. Open defects carried forward

- FD-BUG-01 (S2): `track_ids` rejected.
- FD-BUG-02 (S3): `score` alias rejected.
- FD-BUG-03 (S2): no `/api/v1/ws/alerts`.
- FD-BUG-04 (S1): no fight classifier for F6.2.
- FD-BUG-05 (S4): contract doc inconsistency.

See `BUG-REPORT.md` for reproduction steps and owners.
