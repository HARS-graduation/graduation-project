# Fight Detection - Bug Report

**Owner:** Mohamed Ezzat
**Scope:** F5.1 - F5.5 frontend, F6.2 - F6.5 testing
**Environment:** Windows 11, Python 3.11.9, FastAPI 0.165.2, pytest 9.2.0,
Node 24, Chrome 131, Selenium 4.44.0
**Repository:** `HARS-graduation/graduation-project`
**Date:** 2026-12-08

## Severity

| Level | Meaning |
| --- | --- |
| S1 | Blocker: a required acceptance path cannot run at all. |
| S2 | Major: a required feature is wrong or impossible on the live stack. |
| S3 | Minor: workaround exists, limited user impact. |
| S4 | Cosmetic or documentation. |

## Open defects

| ID | Severity | Title | Affects | Owner / dependency | Status |
| --- | --- | --- | --- | --- | --- |
| FD-BUG-01 | S2 | Multi-person fight cannot be stored: `track_ids` rejected | F5.3, F6.3 | Backend API / F3.1, F4.1 | Open |
| FD-BUG-02 | S3 | `score` alias rejected, only `confidence` accepted | F6.3, contract | Backend API / F3.1, F4.1 | Open |
| FD-BUG-03 | S2 | No alert push endpoint `/api/v1/ws/alerts` | F5.4, F6.4 | Backend realtime / F4.4 | Open |
| FD-BUG-04 | S1 | No fight classifier or model output in the repository | F6.2 | ML / F2.4, F1.5 | Open |
| FD-BUG-05 | S4 | Contract document still lists alert push as Sprint 2 | F4.4 planning | Docs / API owner | Open |

---

## FD-BUG-01 - Multi-person fight cannot be stored

**Severity:** S2 (major)
**Component:** `backend/app/schemas.py`, `AlertCreate`
**Found by:** F6.3 contract test and F6.4 live probe

**Steps to reproduce**

1. Start the backend.
2. `POST /api/v1/alerts` with a valid fight payload plus
   `"track_ids": ["T-201", "T-202"]`.

**Expected:** the alert is stored with both involved persons and returned with a
`track_ids` list, so the console can highlight both.

**Actual:** HTTP 400 `validation_error`:

```json
{"error":{"code":"validation_error","message":"Request validation failed.",
 "details":[{"field":"track_ids","message":"Extra inputs are not permitted"}]}}
```

`AlertCreate` uses `extra="forbid"` and only exposes one optional `track_id`.
The target F3.1/F4.1 contract assigns multiple involved persons to one fight.

**Impact:** the live console can only highlight one person. Multi-person
highlighting is verified with the mock scene and overlay unit tests, not with
the live API. F5.3 and F6.3 cannot be fully signed off.

**Evidence**

- `qa/fight-detection/tests/test_fight_event_api.py::test_fight_event_accepts_involved_track_ids`
  (strict xfail).
- `qa/fight-detection/results/e2e-latency.json` -> `track_ids_probe`.
- `qa/fight-detection/results/e2e-latency.md`.

**Workaround:** one `track_id` is rendered; the mock dataset uses two to prove
the UI behaviour. No silent field dropping: the backend rejects the payload.

**Suggested fix:** add `track_ids: list[str] = []` to `AlertCreate` and
`AlertOut`, persist it (for example a JSON column or an alert-track table), keep
`track_id` as the primary person for backward compatibility, and add a filter or
contract note for consumers.

---

## FD-BUG-02 - `score` alias rejected

**Severity:** S3 (minor)
**Component:** `backend/app/schemas.py`, `AlertCreate`

**Steps to reproduce**

1. `POST /api/v1/alerts` with `"score": 0.93` and no `confidence`.

**Expected:** the score is accepted or normalised to `confidence`, matching the
fight schema used by the UI and F3.1.

**Actual:** HTTP 400 with two details: `confidence` is required and `score` is an
extra input.

**Impact:** producers must translate the field name before ingest. The console
already reads either name, so the user-facing impact is small, but the contract
is inconsistent across documents and services.

**Evidence:** `test_fight_event_accepts_score_alias` (strict xfail),
`e2e-latency.json` -> `score_probe`.

**Suggested fix:** accept `score` as an alias with a `model_validator`, or rename
the field in the contract and update every producer in the same release.

---

## FD-BUG-03 - No alert push endpoint

**Severity:** S2 (major)
**Component:** backend realtime, `/api/v1/ws/alerts`
**Found by:** F6.4 live probe and F5.4 channel health

**Steps to reproduce**

1. Start the backend.
2. Open a WebSocket to `ws://127.0.0.1:8000/api/v1/ws/alerts` from the console
   origin.

**Expected:** the socket accepts and pushes new alert envelopes, so the console
updates without polling.

**Actual:** handshake fails with HTTP 403. The route does not exist. The console
falls back to polling every 3 s by default (500 ms in the latency run) and shows
the reason in the connection card.

**Impact:** new alerts reach the screen only on the next poll; the fallback adds
one request per console per interval and cannot meet a sub-second push budget.
F5.4 is verified in fallback mode, not push mode. F6.4 passes on latency but the
push path is unverified.

**Evidence**

- `e2e-latency.json` -> `ws_alerts` (`{"state": "error"}`) and the Chrome console
  log (`Unexpected response code: 403`).
- `qa/fight-detection/evidence/e2e-console.png` shows `Polling` and the fallback
  note.
- `docs/api-contract.md` still lists the alert push as Sprint 2.

**Workaround:** polling is automatic and lossless at the alert level. The
adapter already understands the planned envelope `{type: "alert", alert: {...}}`,
so no frontend change is needed when F4.4 lands.

**Suggested fix:** add an `AlertsConnectionManager` mirroring
`TrackingConnectionManager`, broadcast on create and status change, and send the
same `AlertOut` shape used by REST.

---

## FD-BUG-04 - No fight classifier or model output

**Severity:** S1 (blocker)
**Component:** ML pipeline, F2.4
**Found by:** F6.2 preparation

**Steps to reproduce**

1. Search the repository for a trained fight model, inference service, or
   recorded model scores.
2. Attempt to run the F6.2 harness against model output.

**Expected:** a fight classifier, its preprocessing, and per-window scores or a
predictions file that the harness can consume.

**Actual:** no model artifact, inference entry point or prediction export exists
in the repository. The DVC/pipeline scaffolding present covers detection and
tracking, not fight classification or a model evaluation report.

**Impact:** F6.2 cannot measure precision, recall or F1 on real model output.
The harness, fixtures, threshold sweep, matching rules and report generator are
complete and pass their own tests, but the result is marked
`dependency-blocked`.

**Evidence**

- `qa/fight-detection/results/model-behavior.md` (status block at the top).
- `qa/fight-detection/results/model-behavior.json` -> `dependency.status`.
- `qa/fight-detection/model-behavior/scenarios.json` is explicitly labelled as
  illustrative score replays, not model output.

**Workaround:** the method and alert rules are validated with synthetic series
so the review can start now. Replace scores with model output and re-run the
same command.

**Suggested fix:** deliver F2.4 with a documented score producer, clip hashes and
the dataset split, then run `python qa/fight-detection/model-behavior/evaluate.py`
against the real series.

---

## FD-BUG-05 - Contract document still lists alert push as Sprint 2

**Severity:** S4 (documentation)
**Component:** `docs/api-contract.md`

**Expected:** the contract marks `/api/v1/ws/alerts` consistently with the F4.4
plan and the console integration.

**Actual:** line 553 still says the alert WebSocket push is Sprint 2, while the
frontend is built against it and F5.4/F6.4 assume it. Readers cannot tell whether
it is in scope.

**Impact:** planning and test sign-off ambiguity only.

**Suggested fix:** update the section with owner, envelope, and target date, or
mark it explicitly deferred and point to polling as the interim contract.

---

## Resolved during this work

These were found while running the UI, E2E and visual checks and are fixed in the
delivered code. Each has a regression check in `REGRESSION.md`.

| ID | Severity | Defect | Fix | Regression |
| --- | --- | --- | --- | --- |
| FD-FIX-01 | S3 | `MOCK FEED` badge stayed visible in live API mode because it was a static span | Added `#sourceBadge` and toggled it with the mode | UI-12, E2E screenshot |
| FD-FIX-02 | S3 | A 500 ms poll interval displayed as `1 s` | `formatPoll` shows milliseconds below one second | E2E `channel_note` and connection card |
| FD-FIX-03 | S2 | Camera rail listed only cameras that already had alerts (1 of 4 after a live run) | Fetch `/api/v1/cameras` and keep the alert-derived list as fallback | E2E screenshot shows 4 cameras |
| FD-FIX-04 | S3 | Live viewer title and tag showed CAM-002 while the selected alert was on CAM-003 | Prefer the selected alert camera, fall back to the filter | E2E screenshot |
| FD-FIX-05 | S3 | Keyboard handler threw on a target without `matches` (document/window) | Guard `event.target.matches` | UI-10 |
| FD-FIX-06 | S3 | Fractional replay frames produced `undefined` during play | Floor the frame index before lookup | UI-01, UI-02, mock screenshot |
| FD-FIX-07 | S3 | A simulated live event could sort below the newest seed event | Timestamp live events after the newest stored event | UI-09 |
| FD-FIX-08 | S3 | A UI assertion expected 7 visible at sensitivity 100 while the lowest score is 0.34, below the 0.4 floor | Corrected the expected result to 6 visible and 1 outside the floor | UI-05 |

## Not defects (documented limitations)

1. **CORS is limited to `localhost:5173` and `localhost:3000`.** Serving the
   console elsewhere requires a backend configuration change. This is deliberate
   and documented in the console README.
2. **The tracking socket carries boxes, not video.** Live mode therefore shows
   the tracking surface with boxes, not a camera image. A media stream is a
   separate backend task, not a frontend defect.
3. **Clock skew guard rejects timestamps more than five minutes in the future.**
   This is intended protection; tests use current timestamps.
4. **`status_by` trusts `X-User-Id`.** Identity is out of scope for this sprint;
   the console sends the operator label it is configured with.

## Reproduce the evidence

```powershell
# from the repository root
python -m pytest qa/fight-detection/tests -q
python qa/fight-detection/tools/run_ui_tests.py
python qa/fight-detection/tools/run_e2e_latency.py
python qa/fight-detection/model-behavior/evaluate.py
```

Machine-readable output: `qa/fight-detection/results/`.
Screenshots: `qa/fight-detection/evidence/`.
