# Fight Detection - Final Acceptance Record

**Owner:** Mohamed Ezzat
**Date:** 2026-12-08
**Scope:** F5.1 - F5.5 frontend, F6.2 - F6.5 testing
**Overall status:** conditionally accepted. All frontend work is delivered and
tested; four dependency defects limit live sign-off for F5.3, F5.4 and F6.2.

## 1. Deliverables

| Deliverable | Location | State |
| --- | --- | --- |
| Fight alert console | `frontend/fight-alert-console/` | Delivered |
| F5.1 design note | `docs/F5.1-fight-alert-ui-design.md` | Delivered |
| Generated replay scene and ground truth | `frontend/fight-alert-console/data/`, `frames/` | Delivered |
| Model behaviour harness | `qa/fight-detection/model-behavior/` | Delivered, dependency-blocked |
| API, rule, model and mock tests | `qa/fight-detection/tests/` | Delivered |
| Browser UI suite | `frontend/fight-alert-console/test-runner.html`, `tools/run_ui_tests.py` | Delivered |
| End-to-end latency suite | `qa/fight-detection/tools/run_e2e_latency.py` | Delivered |
| Bug report | `qa/fight-detection/BUG-REPORT.md` | Delivered |
| Regression record | `qa/fight-detection/REGRESSION.md` | Delivered |
| Result artefacts and evidence | `qa/fight-detection/results/`, `evidence/` | Delivered |

## 2. Task-by-task acceptance

### F5.1 - Fight alert UI design: PASS

Criteria: a documented, implemented operator layout with clear hierarchy,
severity language, states and responsive behaviour.

Evidence:

- `docs/F5.1-fight-alert-ui-design.md` covers layout, components, states,
  interaction, accessibility and traceability.
- `frontend/fight-alert-console/docs/console-mock.png` shows the implemented design.
- UI-01 and UI-14 pass.

No open defects specific to this task.

### F5.2 - Alert panel and event timeline: PASS

Criteria: alerts render newest-first with score, camera, people and reason;
timeline groups events; decisions are one-way and race-safe.

Evidence:

- UI-01, UI-03, UI-06, UI-07, UI-08, UI-10, UI-13 pass.
- `test_status_transition_is_one_way` and `test_unknown_alert_is_404` pass.
- The mock and the real backend both enforce one-way decisions.

No open defects specific to this task.

### F5.3 - Fight highlight overlay: PARTIAL, live multi-person blocked

Criteria: involved persons are highlighted on the video, bystanders are
distinguished, geometry stays aligned under resize, invalid boxes are handled.

Passing evidence:

- Letterbox, scaling, connector and hit-test unit tests pass.
- UI-02 passes: two involved boxes, one bystander, connector, banner.
- `console-overlay.png` shows the rendered overlay on the generated scene.
- Invalid boxes are skipped and counted.

Blocked evidence:

- The live API rejects `track_ids` (FD-BUG-01), so a fight with more than one
  involved person cannot be stored or replayed from the backend. Live
  highlighting is limited to a single `track_id`.
- Accepted for the mock and unit scope; not accepted for multi-person live data
  until F3.1/F4.1 is fixed.

### F5.4 - Backend alerts integration and live display: PARTIAL, push blocked

Criteria: real alerts drive the screen; latency and channel are visible; the UI
degrades explicitly when push is missing; decisions persist.

Passing evidence:

- E2E run: ingest 23.9 ms, read 7.1 ms, ingest-to-screen 104.3 ms at 500 ms
  polling, decision 30.8 ms, all within budget.
- The console uses `/api/v1/alerts`, `/api/v1/cameras` and
  `/api/v1/ws/tracking/{camera_id}`.
- UI-11 and UI-12 show actionable offline and timeout states.
- Adapter tests cover push, polling fallback, retries and timeouts.

Blocked evidence:

- `/api/v1/ws/alerts` returns 403 (FD-BUG-03), so true push display is not
  verified against the backend. The console correctly reports `Polling` and the
  reason. Accepted for REST plus polling; push remains a dependency.

### F5.5 - Alert sensitivity control and UI error handling: PASS

Criteria: sensitivity maps to a visible threshold, hides low-score alerts, is
persisted, and errors are specific and recoverable.

Evidence:

- UI-04: sensitivity 0 gives a 90% threshold, 1 shown, 6 hidden.
- UI-05: sensitivity 100 gives a 40% floor, 6 shown, 1 outside the floor.
- UI-11 and UI-12: offline and HTTP-unreachable states show a title, guidance,
  retry and keep the last data.
- Error mapping covers 401/403, 404, 5xx, timeout, network and contract errors.
- Reduced motion is respected.

No open defects specific to this task.

### F6.2 - Fight model behaviour testing: BLOCKED

Criteria: measure precision, recall, F1, false alarms and misses on real model
output, including false-alarm traps and short fights.

Delivered:

- A deterministic rule engine for threshold, 1.5 s persistence, 10 s cooldown
  and interval matching, with 9 unit tests.
- Eight scenarios including hug, sports, crowd, camera shake, single person,
  short scuffle and two fights inside the cooldown.
- A threshold sweep from 0.40 to 0.90 and a generated markdown report.
- On the illustrative scores at 65%: precision 0.67, recall 0.50, F1 0.57.

Blocked:

- No fight classifier, inference script or prediction export exists in the
  repository (FD-BUG-04), so these numbers validate the method, not the model.
  The harness report is explicitly marked dependency-blocked.

Acceptance requires F2.4 to supply model output, after which the same command
must be re-run unchanged. F6.2 is joint with Ahmed, so both owners must sign off
on the real model results.

### F6.3 - Backend event API and frontend alert testing: PASS WITH KNOWN GAPS

Criteria: exercise the real fight event API and the frontend alert logic,
including validation, filters, decisions and failure modes.

Evidence:

- 14 Python API tests pass: round trip, idempotency, camera enrichment, unknown
  camera, validation, timestamp normalisation, filters, pagination, transitions,
  404, CORS and API key.
- 2 strict xfails document the `track_ids` and `score` gaps.
- 32 JavaScript tests pass: model, overlay, adapter and mock data.
- 14 browser checks pass.

Known gaps are FD-BUG-01 and FD-BUG-02 and do not invalidate the tested paths;
they block the target contract fields.

### F6.4 - End-to-end integration and latency: PASS in polling mode

Criteria: prove the real backend and real frontend work together and measure
latency within budget.

Evidence:

- The suite starts uvicorn and the console server, drives Chrome, ingests an
  alert, waits for the card, confirms it and reads the persisted decision.
- Latest run: ingest 23.9 ms, screen 104.3 ms, decision 30.8 ms, channel polling.
- Decision attribution `M. Ezzat` persisted through `X-User-Id`.
- Evidence: `results/e2e-latency.json`, `results/e2e-latency.md`,
  `evidence/e2e-console.png`.

Condition: the push variant is unverified until FD-BUG-03 is fixed. The polling
variant passes every latency and correctness check.

### F6.5 - Bug reporting, regression and final acceptance: PASS

Criteria: defects are recorded with reproduction and evidence; regressions are
checked; acceptance is explicit about what is and is not signed off.

Evidence:

- `BUG-REPORT.md`: five open defects with severity, reproduction, impact,
  evidence, owner and suggested fix; eight resolved defects; documented
  limitations.
- `REGRESSION.md`: suite matrix, three consecutive green runs, regression rules
  and per-fix checks.
- This document records the final position, including blockers.

## 3. Summary scorecard

| Task | Status | Blocker |
| --- | --- | --- |
| F5.1 UI design | PASS | - |
| F5.2 Alert panel and timeline | PASS | - |
| F5.3 Highlight overlay | PARTIAL | FD-BUG-01 |
| F5.4 Backend live display | PARTIAL | FD-BUG-03 |
| F5.5 Sensitivity and errors | PASS | - |
| F6.2 Model behaviour | BLOCKED | FD-BUG-04 |
| F6.3 API and frontend testing | PASS WITH GAPS | FD-BUG-01, FD-BUG-02 |
| F6.4 End-to-end and latency | PASS (polling) | FD-BUG-03 for push |
| F6.5 Bug and regression process | PASS | - |

## 4. Sign-off

| Role | Name | Decision | Date |
| --- | --- | --- | --- |
| Frontend and QA owner | Mohamed Ezzat | Accept F5.1, F5.2, F5.5, F6.3, F6.4 (polling), F6.5; conditionally accept F5.3, F5.4; hold F6.2 | 2026-12-08 |
| Backend API reviewer | pending | Required for FD-BUG-01, FD-BUG-02 | - |
| Realtime reviewer | pending | Required for FD-BUG-03 | - |
| ML reviewer | Ahmed (joint F6.2) | Required for FD-BUG-04 and joint model sign-off | - |
| Project lead | pending | Final acceptance after dependencies | - |

## 5. Conditions to close

1. Add `track_ids` to the alert schema, persistence and responses, then remove
   the strict xfail and re-run F6.3 and F6.4 with a two-person live alert.
2. Accept the `score` alias or align every producer and document the choice.
3. Implement `/api/v1/ws/alerts` with the same `AlertOut` shape; then re-run F6.4
   with push enabled and record the lower latency.
4. Deliver the F2.4 classifier output; replace the illustrative score series and
   re-run the F6.2 harness without changing the method.
5. Update `docs/api-contract.md` so the push endpoint status matches reality.

When these are complete, repeat `python qa/fight-detection/tools/run_all.py` and
update this record with the new evidence.
