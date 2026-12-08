# Fight Detection - Handoff

**Prepared for:** Mohamed Ezzat
**Date:** 2026-12-08
**Repository:** `HARS-graduation/graduation-project`
**Tasks:** F5.1 - F5.5 frontend, F6.2 - F6.5 testing

## 1. What is in this handoff

```
frontend/fight-alert-console/       new console package (F5.1 - F5.5)
docs/F5.1-fight-alert-ui-design.md  new design note
qa/fight-detection/                 new test and evidence package (F6.2 - F6.5)
```

No existing repository file was modified. The work adds a new frontend package,
a new design document and a new QA tree, so it can be copied over the repository
root without touching backend code or the existing dashboards.

A ready-to-unzip archive is at the workspace root:
`fight-detection-changed-files.zip`. Unzip it over the repository root, keeping
the folder structure.

## 2. Task status

| Task | Status | Notes |
| --- | --- | --- |
| F5.1 Fight alert UI design | Done | Design note plus implemented layout. |
| F5.2 Alert panel and event timeline | Done | Filters, timeline, one-way decisions, keyboard. |
| F5.3 Highlight overlay | Done for mock and units; live multi-person blocked | Backend rejects `track_ids` (FD-BUG-01). |
| F5.4 Backend integration and live display | Done with REST and polling; push blocked | `/api/v1/ws/alerts` missing (FD-BUG-03). |
| F5.5 Sensitivity and error handling | Done | Threshold, presets, hidden count, actionable errors. |
| F6.2 Model behaviour | Harness ready, blocked | No F2.4 classifier or predictions (FD-BUG-04). |
| F6.3 API and frontend testing | Done with known gaps | 14 API, 32 JS and 14 browser checks. |
| F6.4 End-to-end and latency | Done in polling mode | Real backend plus Chrome, 104.3 ms to screen. |
| F6.5 Bugs, regression, acceptance | Done | Bug report, regression record, acceptance and PDFs. |

Full detail: `qa/fight-detection/ACCEPTANCE.md`.
Defects: `qa/fight-detection/BUG-REPORT.md`.
Regression: `qa/fight-detection/REGRESSION.md`.

## 3. Apply the change

Option A - unzip:

```powershell
Expand-Archive -Path fight-detection-changed-files.zip -DestinationPath <repo-root> -Force
```

Option B - copy the three paths from this folder into the repository root.

Then verify:

```powershell
cd <repo-root>
node --test qa/fight-detection/tests/*.test.js
python -m pytest qa/fight-detection/tests -q
python qa/fight-detection/tools/run_ui_tests.py
python qa/fight-detection/tools/run_e2e_latency.py
python qa/fight-detection/model-behavior/evaluate.py
```

Or run everything at once:

```powershell
python qa/fight-detection/tools/run_all.py
```

Prerequisites: Python 3.11, Node 20+, Chrome or Edge, and the packages listed in
`qa/fight-detection/README.md`.

## 4. Run the console

Mock mode, no backend:

```powershell
start frontend/fight-alert-console/index.html
```

Live mode:

```powershell
# terminal 1, repository root
python -m http.server 5173

# terminal 2, repository root
cd backend
python -m uvicorn app.main:app --port 8000
```

Open
`http://localhost:5173/frontend/fight-alert-console/index.html?mode=http`.

Port 5173 matters: the backend CORS allow-list only includes
`http://localhost:5173` and `http://localhost:3000`.

## 5. Evidence index

| Evidence | Path |
| --- | --- |
| Design note | `docs/F5.1-fight-alert-ui-design.md` |
| Mock console screenshot | `frontend/fight-alert-console/docs/console-mock.png` |
| Overlay close-up | `qa/fight-detection/evidence/console-overlay.png` |
| Offline state | `qa/fight-detection/evidence/console-offline.png` |
| Browser suite result | `qa/fight-detection/evidence/ui-runner.png` |
| Live backend screenshot | `qa/fight-detection/evidence/e2e-console.png` |
| Latest suite summary | `qa/fight-detection/results/summary.md` |
| Latency detail | `qa/fight-detection/results/e2e-latency.md` |
| Model harness report | `qa/fight-detection/results/model-behavior.md` |
| PDF records | `qa/fight-detection/pdf/` |

Latest automated result: 32 JavaScript tests, 23 Python tests plus 2 documented
xfails, 14 browser checks, E2E pass in polling mode, model harness runs but is
dependency-blocked.

## 6. Blockers to hand back

| ID | Severity | Owner | Needed |
| --- | --- | --- | --- |
| FD-BUG-01 | S2 | Backend API (F3.1/F4.1) | Accept and persist `track_ids` for multi-person fights. |
| FD-BUG-02 | S3 | Backend API (F3.1/F4.1) | Accept `score` or align every producer. |
| FD-BUG-03 | S2 | Realtime (F4.4) | Implement `/api/v1/ws/alerts`. |
| FD-BUG-04 | S1 | ML (F2.4/F1.5), joint with Ahmed | Deliver the classifier and per-window scores; F6.2 needs both owners to sign off. |
| FD-BUG-05 | S4 | Docs / API owner | Update the push-endpoint status in the contract. |

The console and the test suites already handle the target contract. When these
land, re-run the suites; the two strict xfails will fail until they are updated,
which is intentional.

## 7. Notes

- There is no git executable in the delivery environment, so the change is
  delivered as files and a zip, not as a commit. Apply it with git in the
  repository and commit normally.
- The replay scene is generated, not a real dataset. It exists to make F5.3 and
  the UI states demonstrable without the F2.4 model.
- The QA counts and latency figures in the documents match the archived results
  in `qa/fight-detection/results/` from 2026-12-08.
