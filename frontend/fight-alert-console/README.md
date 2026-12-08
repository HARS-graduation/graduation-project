# Fight Alert Console

Frontend deliverable for Mohamed Ezzat's F5.1 - F5.5 tasks in the Fight Detection
plan. It is a dependency-aware console built on the existing alerts REST API and
the existing tracking WebSocket, with no framework and no build step.

![Console in mock mode](docs/console-mock.png)

## What it does

| Task | Delivered |
| --- | --- |
| F5.1 Fight alert UI design | Three-column operator layout: camera rail, video viewer with overlay, event and alert rails. Severity language, empty/loading/stale/error states. Design note in `docs/F5.1-fight-alert-ui-design.md`. |
| F5.2 Alert panel and event timeline | Filterable alert cards, grouped minute timeline, detail sheet, confirm/dismiss decisions with one-way state and 409 recovery, search, keyboard navigation. |
| F5.3 Fight highlight overlay | Canvas overlay on the video with letterbox-aware xyxy boxes, involved persons emphasised, bystanders muted, connector between involved persons, pulse, hit testing and invalid-box reporting. |
| F5.4 Backend alerts integration and live display | Live REST integration with retries, timeouts, contract validation, automatic `/api/v1/ws/alerts` upgrade when F4.4 lands, polling fallback, latency and channel health. |
| F5.5 Sensitivity control and error handling | 0 - 100 sensitivity mapped to a confidence threshold with presets, hidden-count feedback, persisted setting, explicit offline/timeout/401/404/500/contract errors, stale-data watchdog and toasts. |

## Run it

### Mock mode (no backend)

Open `frontend/fight-alert-console/index.html` in Chrome or Edge. The console
loads a generated 72-frame scene, seven fight alerts and a mock live stream.

Optional query parameters:

| Parameter | Meaning |
| --- | --- |
| `select=EVT-1001` | Select an alert on load. |
| `paused=1` | Start with the replay paused. |
| `frame=20` | Jump to a replay frame. |
| `sensitivity=0..100` | Initial sensitivity. |
| `camera=CAM-002` | Initial camera filter. |
| `live=1&liveMs=5000` | Emit a mock live alert every 5 s. |
| `fail=offline`, `fail=api`, `fail=malformed` | Exercise the error paths. |

### Live mode (real backend)

Serve the repository on port 5173 so the backend CORS allow-list matches, then
start the API:

```powershell
# terminal 1 - from the repository root
python -m http.server 5173

# terminal 2 - from the repository root
cd backend
python -m uvicorn app.main:app --port 8000
```

Open
`http://localhost:5173/frontend/fight-alert-console/index.html?mode=http`.

Useful live parameters: `api=http://127.0.0.1:8000`, `poll=3000`,
`timeout=4000`, `ws=0` to force polling.

The console uses the real `POST/GET/PATCH` alert endpoints, the
`/api/v1/cameras` registry and `/api/v1/ws/tracking/{camera_id}`. When
`/api/v1/ws/alerts` exists it upgrades to push automatically; until then the
header, health panel and channel note say `Polling` and why.

## Interaction

| Key | Action |
| --- | --- |
| `Space` | Play/pause the replay. |
| `Left` / `Right` | Step one frame. |
| `Up` / `Down` | Previous/next visible alert. |
| `Esc` | Clear the selection. |

Buttons expose the same actions for pointer and touch users. Decisions are
one-way: a confirmed or dismissed alert locks its buttons, and a concurrent
decision returns 409 and refreshes the row.

## Data contract

The console normalises both shapes:

- **Current backend:** `confidence`, one optional `track_id`, `event_type`,
  `status`, `status_by`.
- **Target F3.1/F4.1 contract:** `score`, `track_ids`/`involved_track_ids`,
  optional `tracks[]` with `[x1, y1, x2, y2]`, `/api/v1/ws/alerts` push.

Missing target fields do not break the UI: a single `track_id` still highlights
one person, and polling keeps the screen current. The gaps are defects, not
silent fallbacks - see `qa/fight-detection/BUG-REPORT.md`.

## Files

```
index.html                     layout and element ids
test-runner.html               14 in-browser UI checks used by Selenium
assets/app.js                  state, rendering, live channel, keyboard, hooks
assets/fight-model.js          pure normalisation, sensitivity, merge and timeline logic
assets/fight-api.js            REST + WebSocket + polling adapter
assets/fight-overlay.js        letterbox fit, boxes, connector, hit test
assets/mock-data.js            cameras, seed alerts, mock live stream, failure modes
assets/styles.css              visual system, responsive layout, reduced motion
data/scene.json, data/scene.js generated ground truth and replay events
frames/*.webp                  generated replay frames
tools/generate_scene.py        regenerates the scene, frames and events
docs/console-mock.png          screenshot used by this README
```

## Tests

```powershell
# from the repository root
node --test qa/fight-detection/tests/*.test.js
python -m pytest qa/fight-detection/tests -q
python qa/fight-detection/tools/run_ui_tests.py
python qa/fight-detection/tools/run_e2e_latency.py
```

The browser suite drives the real console in headless Chrome; the end-to-end
suite starts the real backend and console and measures ingest, screen and
decision latency. Results land in `qa/fight-detection/results/`.

## Regenerate the replay scene

```powershell
python frontend/fight-alert-console/tools/generate_scene.py
```

Requires Pillow. The generator writes deterministic frames, exact xyxy ground
truth and the two replay events used by the console.
