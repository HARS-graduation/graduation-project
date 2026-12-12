# HORUS Backend Guide

This guide is the single entry point for anyone who needs to run, test, integrate
with, or evaluate the HORUS FastAPI backend. It describes the behaviour that is
actually implemented in `backend/`, not an aspirational design.

Related documents:

- [`api-contract.md`](api-contract.md) - canonical request/response and WebSocket contract.
- [`../api/openapi.json`](../api/openapi.json) - generated OpenAPI document.
- [`../api/tracking.schema.json`](../api/tracking.schema.json) - standalone JSON Schema for the tracking contract.
- [`../api/fight.schema.json`](../api/fight.schema.json) - standalone JSON Schema for fight events, review updates and WebSocket alerts.
- [`database-design.md`](database-design.md) - production PostgreSQL/PostGIS design.
- [`../db/schema.postgres.sql`](../db/schema.postgres.sql) - executable production schema.

---

## 1. What the backend does

The backend is one FastAPI service that provides:

- a camera registry,
- alert ingestion, listing, filtering and operator decisions,
- tracking-frame ingestion from the AI pipeline,
- fight-detection ingestion, history, filtering and operator review,
- latest-frame retrieval per camera,
- real-time tracking frames and fight alerts over WebSocket, and
- a liveness endpoint with a database check.

The runtime store is SQLite through Python's standard `sqlite3` module. The
production target is PostgreSQL with PostGIS, and the full schema already exists
in `db/schema.postgres.sql`; the route layer and JSON contract are designed to
survive that storage swap unchanged.

The Pydantic models in `backend/app/schemas.py` are the executable version of the
contract. `api/tracking.schema.json` and `api/fight.schema.json` are generated
from those same models, so the AI team and the frontend team can validate payloads
without importing the backend.

---

## 2. Architecture overview

```
backend/app/
  main.py        FastAPI app factory, alert/camera/tracking routes, exception handlers
  routers/fights.py  fight REST routes, fight WebSocket endpoints and alert hooks
  config.py      Settings read from environment variables
  schemas.py     Pydantic request/response models and validators
  repository.py  all SQL and row-to-dict mapping
  db.py          SQLite connection, schema bootstrap, demo seed data
  realtime.py    tracking and fight WebSocket subscriber managers
  errors.py      ApiError type and the standard error envelope
```

Request flow for tracking ingestion:

```
AI pipeline
   |
   |  POST /api/v1/tracking/ingest   (X-API-Key when configured)
   v
FastAPI route  ->  validate with TrackingFrameIngest
               ->  confirm the camera exists and is active
               ->  insert the frame into SQLite
               ->  update the in-memory latest-frame cache
               ->  broadcast the frame to that camera's WebSocket subscribers
```

Request flow for fight detection:

```
AI fight model
   |
   |  POST /api/v1/fights/ingest   (X-API-Key when configured)
   v
FastAPI route  ->  validate with FightEventCreate
               ->  confirm the camera exists and is active
               ->  insert the event into SQLite (fight_events)
               ->  broadcast fight_alert to global and camera subscribers
               |
               |  dashboard: GET /api/v1/fights, GET /{event_id}
               v
PATCH /api/v1/fights/{event_id}
               ->  active -> confirmed | dismissed | resolved
               ->  persist reviewer, timestamp and note
               ->  broadcast fight_update to global and camera subscribers
```

The latest-frame cache is a dictionary owned by a single app instance. It makes
`GET .../latest` and a new WebSocket connection fast. When the cache has no frame
for a camera, both paths fall back to SQLite, so a restart still returns the last
persisted frame.

Key runtime properties:

- One tracking frame can contain zero or more tracked people.
- Frames that arrive out of order are still persisted but do not replace the
  latest cache and are not broadcast.
- WebSocket subscribers are grouped by `camera_id`; a tracking broadcast never
  crosses camera groups.
- Fight alerts go to a global subscriber set plus the matching camera group, so
  both dashboard views stay live.
- A failed or disconnected WebSocket is removed during broadcast without failing
  the ingestion or review request.
- Fight review is a one-way transition from `active`; terminal events are
  immutable.

---

## 3. Requirements and installation

- Python 3.11 or newer (the project is tested on Python 3.12).
- pip.

```powershell
cd graduation-project
python -m pip install -r requirements.txt
```

`requirements.txt` installs FastAPI, Uvicorn, Pydantic, pytest and HTTPX. Install
`requirements-dev.txt` as well when you want to run the PostgreSQL schema
validation:

```powershell
python -m pip install -r requirements-dev.txt
```

No database server is needed for the backend itself. The SQLite file is created
automatically on first start.

---

## 4. Configuration

Configuration is read from environment variables in `backend/app/config.py`.

| Variable | Default | Meaning |
| --- | --- | --- |
| `ALERTS_DB_PATH` | `data/alerts.db` | SQLite file used by the running service. Parent directories are created automatically. |
| `INGEST_API_KEY` | empty | Shared secret checked against `X-API-Key` on `POST /api/v1/alerts`, `POST /api/v1/tracking/ingest` and `POST /api/v1/fights/ingest`. Empty disables auth for local development. |
| `CORS_ORIGINS` | `http://localhost:5173,http://localhost:3000` | Comma-separated browser origins allowed to call the API. |
| `SEED_DEMO_CAMERAS` | `1` | When truthy, insert the four demo cameras and the camera graph on startup. `0`, `false` or `no` disables seeding. |

The service does not read `DATABASE_URL`. The SQLite path is configured with
`ALERTS_DB_PATH`; the PostgreSQL schema is validated separately by
`scripts/validate_schema.py`.

Example for the current PowerShell session:

```powershell
$env:ALERTS_DB_PATH = "data/alerts.db"
$env:INGEST_API_KEY = "local-dev-secret"
$env:CORS_ORIGINS = "http://localhost:5173"
$env:SEED_DEMO_CAMERAS = "1"
```

If Uvicorn is started with `--env-file`, the same variables can live in a `.env`
file based on [`.env.example`](../.env.example). Never commit a real secret.

Seeded demo cameras:

| Camera | Name | Zone |
| --- | --- | --- |
| `CAM-001` | Main Gate | Outdoor |
| `CAM-002` | Main Corridor | Building A |
| `CAM-003` | Lab Block | Building B |
| `CAM-004` | Parking | Outdoor |

---

## 5. Run the backend locally

```powershell
cd graduation-project/backend
uvicorn app.main:app --reload --port 8000
```

With an environment file:

```powershell
uvicorn app.main:app --reload --port 8000 --env-file ..\.env
```

Useful URLs:

| URL | Purpose |
| --- | --- |
| `http://127.0.0.1:8000/` | Service banner and endpoint list |
| `http://127.0.0.1:8000/docs` | Swagger UI (interactive) |
| `http://127.0.0.1:8000/redoc` | ReDoc reference |
| `http://127.0.0.1:8000/openapi.json` | OpenAPI document |
| `http://127.0.0.1:8000/health` | Liveness plus `SELECT 1` database check |

`GET /health` returns:

```json
{"status": "ok", "database": "ok", "version": "0.1.0-sprint1"}
```

The `version` in the live response reflects the service constant; treat it as an
identifier, not a compatibility promise.

---

## 6. REST API reference

All REST responses are JSON. Authentication is required only when
`INGEST_API_KEY` is set, and only on the three ingestion routes.

| Method | Path | Auth | Purpose |
| --- | --- | --- | --- |
| `GET` | `/` | No | Service banner and endpoint list |
| `GET` | `/health` | No | Liveness and database check |
| `GET` | `/api/v1/cameras` | No | List all registered cameras |
| `POST` | `/api/v1/cameras` | No | Register a camera |
| `GET` | `/api/v1/cameras/{camera_id}` | No | Read one registered camera |
| `POST` | `/api/v1/alerts` | Yes when configured | Ingest one alert |
| `GET` | `/api/v1/alerts` | No | List and filter alerts, newest first |
| `GET` | `/api/v1/alerts/{event_id}` | No | Read one alert |
| `PATCH` | `/api/v1/alerts/{event_id}/status` | No | Confirm or dismiss an alert |
| `POST` | `/api/v1/tracking/ingest` | Yes when configured | Ingest one tracking frame |
| `GET` | `/api/v1/tracking/{camera_id}/latest` | No | Read the latest tracking frame |
| `WS` | `/api/v1/ws/tracking/{camera_id}` | No | Live tracking frames and heartbeat |
| `POST` | `/api/v1/fights/ingest` | Yes when configured | Ingest one fight detection event |
| `GET` | `/api/v1/fights` | No | List and filter fight events, newest first |
| `GET` | `/api/v1/fights/{event_id}` | No | Read one fight event |
| `PATCH` | `/api/v1/fights/{event_id}` | No | Confirm, dismiss or resolve a fight event |
| `WS` | `/api/v1/ws/fights` | No | Live fight alerts for every camera |
| `WS` | `/api/v1/ws/fights/{camera_id}` | No | Live fight alerts for one camera |

There is currently no tracking history or query endpoint. Only the latest frame
per camera is exposed over REST; every ingested frame is nevertheless persisted
in the `tracking_frames` table. Fight events, by contrast, have full history,
filtering and operator review.

### 6.1 Cameras

`POST /api/v1/cameras` registers a camera and returns `201`:

```json
{
  "camera_id": "CAM-010",
  "name": "Library Entrance",
  "zone": "Building C",
  "latitude": 30.0559,
  "longitude": 31.2788,
  "stream_path": "cam-010",
  "fps_target": 25.0,
  "is_active": true
}
```

`GET /api/v1/cameras` returns an array of camera objects ordered by `camera_id`.
`GET /api/v1/cameras/{camera_id}` returns one object. Both include the computed
fields `status`, `last_seen_at` and `created_at`.

Errors:

| Status | Code | When |
| --- | --- | --- |
| `400` | `validation_error` | Missing or invalid camera fields |
| `404` | `camera_not_found` | `camera_id` is not registered |
| `409` | `camera_already_exists` | `camera_id` is already registered |

### 6.2 Tracking ingest

`POST /api/v1/tracking/ingest` accepts one frame:

```json
{
  "camera_id": "CAM-001",
  "timestamp": "2026-10-27T12:00:00+00:00",
  "frame_id": 1542,
  "frame_width": 1920,
  "frame_height": 1080,
  "tracks": [
    {
      "track_id": 7,
      "global_id": "GID-0001",
      "bbox": [10.0, 20.0, 110.0, 220.0],
      "confidence": 0.92,
      "class_name": "person"
    }
  ]
}
```

A successful request returns `201`:

```json
{
  "status": "accepted",
  "camera_id": "CAM-001",
  "timestamp": "2026-10-27T12:00:00Z",
  "tracks_received": 1
}
```

Validation rules:

- `timestamp` must be ISO-8601 with an offset; it is normalised to UTC.
- `bbox` is `[x1, y1, x2, y2]` with `x2 > x1`, `y2 > y1` and no negative values.
- When `frame_width` or `frame_height` is present, every box must fit inside it.
- `confidence` must be between `0` and `1`.
- `track_id` may be an integer or a non-empty string.
- Unknown fields are rejected.

Errors:

| Status | Code | When |
| --- | --- | --- |
| `401` | `invalid_api_key` | `X-API-Key` missing or wrong while `INGEST_API_KEY` is set |
| `404` | `unknown_camera` | Camera is not registered or is disabled |
| `422` | `validation_error` | Frame payload failed validation |
| `503` | `database_unavailable` | Database operational error; retry with backoff |

### 6.3 Latest tracking frame

`GET /api/v1/tracking/{camera_id}/latest` returns a `TrackingFrameOut`:

```json
{
  "camera_id": "CAM-001",
  "timestamp": "2026-10-27T12:00:00Z",
  "frame_id": 1542,
  "frame_width": 1920,
  "frame_height": 1080,
  "tracks": [],
  "received_at": "2026-10-27T12:00:01Z"
}
```

The route reads the in-memory cache first and falls back to SQLite. Errors:

| Status | Code | When |
| --- | --- | --- |
| `404` | `unknown_camera` | Camera is not registered |
| `404` | `tracking_not_found` | Camera exists but no frame has been ingested |
| `503` | `database_unavailable` | Database operational error; retry with backoff |

### 6.4 Alerts

`POST /api/v1/alerts` ingests one alert:

```json
{
  "event_id": "3f1c2b4a-5d6e-4f70-8a91-b2c3d4e5f601",
  "event_type": "fight",
  "camera_id": "CAM-001",
  "timestamp": "2026-10-27T12:00:00+00:00",
  "confidence": 0.91,
  "track_id": "trk-12",
  "global_id": "GID-0001",
  "clip_uri": "s3://alerts/2026/10/27/evt.mp4",
  "reason": "two persons, sudden motion"
}
```

`event_id` is the idempotency key. A first insert returns `201`; a repeat with the
same `event_id` returns `200` and `"duplicate": true`.

`GET /api/v1/alerts` returns a page:

```json
{
  "items": [],
  "total": 0,
  "limit": 50,
  "offset": 0
}
```

Supported query parameters: `status`, `event_type`, `camera_id`, `global_id`,
`from`, `to`, `min_confidence`, `limit` (1-200) and `offset`.

`GET /api/v1/alerts/{event_id}` reads one alert. `PATCH /api/v1/alerts/{event_id}/status`
accepts `{"status": "confirmed"}` or `{"status": "dismissed"}` plus an optional
`note`. Send `X-User-Id` to record the operator; otherwise `demo-operator` is used.
Only an alert in `new` can be decided, and a second decision returns `409`.

Alert errors:

| Status | Code | When |
| --- | --- | --- |
| `400` | `validation_error` | Body or query does not match the schema |
| `400` | `unknown_camera` | Camera is not registered or is disabled |
| `401` | `invalid_api_key` | `X-API-Key` missing or wrong while configured |
| `404` | `alert_not_found` | `event_id` does not exist |
| `409` | `invalid_status_transition` | Alert is already confirmed or dismissed |

### 6.5 Fight events

`POST /api/v1/fights/ingest` accepts one fight detection event:

```json
{
  "schema_version": "1.0",
  "event_id": "fight-cam-001-20261212T001500Z",
  "camera_id": "CAM-001",
  "timestamp": "2026-12-12T00:15:00Z",
  "start_time": "2026-12-12T00:14:52Z",
  "end_time": "2026-12-12T00:15:08Z",
  "frame_id": 18432,
  "confidence": 0.94,
  "severity": "high",
  "status": "active",
  "involved_track_ids": [7, 12],
  "bounding_boxes": [
    {
      "x1": 412.5,
      "y1": 188.0,
      "x2": 530.0,
      "y2": 702.0,
      "track_id": 7,
      "confidence": 0.93
    }
  ],
  "clip_url": "s3://surveillance-alerts/2026/12/12/CAM-001/fight-cam-001-20261212T001500Z.mp4",
  "snapshot_url": "/evidence/2026/12/12/CAM-001/fight-cam-001-20261212T001500Z.jpg",
  "metadata": {
    "model_name": "fight-lstm-v2",
    "fps": 25,
    "duration_sec": 16,
    "threshold": 0.8
  }
}
```

A new event returns `201`:

```json
{
  "status": "accepted",
  "event_id": "fight-cam-001-20261212T001500Z",
  "camera_id": "CAM-001",
  "duplicate": false,
  "received_at": "2026-12-12T00:15:01Z"
}
```

A repeat with the same `event_id` returns `200` with `"duplicate": true` and the
original `received_at`. It does not insert a second row and does not broadcast a
second `fight_alert`.

Validation rules:

- `schema_version` must match `^\d+\.\d+$`; `"1.0"` is the current contract.
- `event_id` is the idempotency key, 1-128 characters, trimmed.
- `camera_id` must match `^CAM-[A-Za-z0-9_-]+$` and must exist and be active.
- `timestamp` must be ISO-8601 with an offset and is stored as UTC; naive values
  return `422`.
- `confidence` must be between `0` and `1`.
- `severity` is one of `low`, `medium`, `high` or `critical`.
- `status` defaults to `active`.
- `involved_track_ids` accepts integers or non-empty strings.
- `bounding_boxes` entries need non-negative `x1`, `y1`, `x2`, `y2`; `track_id`
  and `confidence` are optional.
- `metadata` accepts the known model diagnostics plus forward-compatible keys.
- Unknown top-level fields are rejected.

Fight ingest errors:

| Status | Code | When |
| --- | --- | --- |
| `401` | `invalid_api_key` | `X-API-Key` missing or wrong while `INGEST_API_KEY` is set |
| `404` | `unknown_camera` | Camera is not registered or is disabled |
| `422` | `validation_error` | Event payload failed validation |
| `503` | `database_unavailable` | Database operational error; retry with backoff |

`GET /api/v1/fights` returns a page, newest first:

```json
{
  "items": [],
  "total": 0,
  "limit": 50,
  "offset": 0
}
```

Supported query parameters:

| Parameter | Type | Meaning |
| --- | --- | --- |
| `camera_id` | string | Exact camera filter |
| `status` | enum | `active`, `confirmed`, `dismissed` or `resolved` |
| `severity` | enum | `low`, `medium`, `high` or `critical` |
| `min_confidence` | float `0..1` | Only events at or above this confidence |
| `from` | ISO-8601 with offset | Lower bound on event `timestamp`, inclusive |
| `to` | ISO-8601 with offset | Upper bound on event `timestamp`, inclusive |
| `limit` | integer `1..200` | Page size, default `50` |
| `offset` | integer `>= 0` | Page offset, default `0` |

Each item is a `FightEventOut`: the ingest fields plus `received_at` and the
optional review fields `reviewed_by` and `reviewed_at`.
`GET /api/v1/fights/{event_id}` returns one event, or `404 fight_not_found`.

`PATCH /api/v1/fights/{event_id}` reviews an event:

```json
{
  "status": "confirmed",
  "note": "operator reviewed the clip"
}
```

The operator identity comes from `X-Reviewer`, then `X-User-Id`, and defaults to
`demo-operator`. The note is stored for audit but is not part of
`FightEventOut`. Only an event in `active` can be reviewed:

```
active -> confirmed
       -> dismissed
       -> resolved
```

`confirmed`, `dismissed` and `resolved` are terminal. A review update broadcasts
a `fight_update` WebSocket envelope.

Review errors:

| Status | Code | When |
| --- | --- | --- |
| `404` | `fight_not_found` | `event_id` does not exist |
| `409` | `invalid_status_transition` | The event is already in a terminal state |
| `422` | `validation_error` | Unknown status, extra body field or note over 500 chars |

---

## 7. Error envelope

Every non-2xx REST response uses one shape:

```json
{
  "error": {
    "code": "unknown_camera",
    "message": "Camera 'CAM-999' is not registered or is disabled. Register it with POST /api/v1/cameras first.",
    "details": { "camera_id": "CAM-999" }
  }
}
```

`details` is optional and may be an object or a list. Validation errors use a list:

```json
{
  "error": {
    "code": "validation_error",
    "message": "Request validation failed.",
    "details": [
      { "field": "confidence", "message": "Input should be less than or equal to 1" }
    ]
  }
}
```

All error codes:

| Code | Typical status | Meaning |
| --- | --- | --- |
| `validation_error` | `400` / `422` | Body or query failed validation. Tracking and fight routes return `422`; other routes return `400`. |
| `unknown_camera` | `400` / `404` | Camera is missing or inactive. Alerts return `400`; tracking and fights return `404`. |
| `invalid_api_key` | `401` | `X-API-Key` missing or wrong while `INGEST_API_KEY` is set. |
| `not_found` | `404` | Unknown route. |
| `method_not_allowed` | `405` | Known route, wrong HTTP verb. |
| `alert_not_found` | `404` | No alert with that `event_id`. |
| `fight_not_found` | `404` | No fight event with that `event_id`. |
| `camera_not_found` | `404` | No camera with that `camera_id`. |
| `tracking_not_found` | `404` | Camera exists but no frame is stored yet. |
| `camera_already_exists` | `409` | Camera registration conflict. |
| `invalid_status_transition` | `409` | Alert or fight event is already in a final state. |
| `internal_error` | `500` | Unexpected failure; logged with a stack trace. |
| `database_unavailable` | `503` | SQLite operational or database error; safe to retry with backoff. |

---

## 8. WebSocket reference

Tracking frames and fight alerts use separate endpoints but share the same
heartbeat convention. Tracking is covered in sections 8.1-8.7 and fight alerts in
section 8.8.

### 8.1 Tracking connect

```
WS /api/v1/ws/tracking/{camera_id}
```

No `X-API-Key` is required; the endpoint uses the same read model as
`GET /api/v1/tracking/{camera_id}/latest`.

### 8.2 Server messages

| Message | When |
| --- | --- |
| `TrackingFrameOut` snapshot | Immediately after connect when a latest frame exists |
| `TrackingFrameOut` live frame | After each accepted ingest that replaces the latest frame |
| `{"type": "pong"}` | Reply to a client heartbeat |
| `{"error": {"code": "unsupported_message", ...}}` | Reply to any other text or binary payload |

Example heartbeat reply:

```json
{"type": "pong"}
```

Example unsupported-message reply:

```json
{
  "error": {
    "code": "unsupported_message",
    "message": "Send 'ping' for heartbeat; tracking frames are server-pushed."
  }
}
```

The socket stays open after `unsupported_message`, so the client can send `ping`
again or keep receiving live frames.

### 8.3 Client messages

The only supported client message is `ping`, after trimming whitespace and
ignoring case. The server replies with `{"type": "pong"}`.

### 8.4 Ordering and isolation

- Frames are pushed only to subscribers of the same `camera_id`.
- A frame whose timestamp is older than the cached latest frame is stored but not
  broadcast and does not replace the cached latest frame.
- A failed send removes that socket and broadcast continues for healthy subscribers.

### 8.5 Reconnect recovery

Every new connection first receives the latest cached frame for that camera when
one exists. If the cache is empty, the server falls back to SQLite. The dashboard
can therefore reconnect without calling the REST latest endpoint first.

### 8.6 Tracking close codes

| Code | Reason | Meaning |
| --- | --- | --- |
| `1000` | - | Normal client or server close |
| `4404` | `unknown_camera` | Camera is not registered; the server accepts then closes immediately |

### 8.7 JavaScript example

```javascript
const ws = new WebSocket("ws://127.0.0.1:8000/api/v1/ws/tracking/CAM-001");

ws.onopen = () => {
  ws.send("ping");
};

ws.onmessage = (event) => {
  const message = JSON.parse(event.data);
  if (message.type === "pong") {
    console.log("heartbeat");
    return;
  }
  if (message.error) {
    console.warn(message.error.code, message.error.message);
    return;
  }
  console.log(message.frame_id, message.tracks.length);
};
```

### 8.8 Fight alert streams

Two fight endpoints share one envelope:

| Endpoint | Scope |
| --- | --- |
| `WS /api/v1/ws/fights` | Every fight event from every camera |
| `WS /api/v1/ws/fights/{camera_id}` | Only events whose `event.camera_id` matches |

No `X-API-Key` is required. The camera endpoint validates `camera_id` against
the camera registry first.

Every server message is a `FightAlertEnvelope`:

```json
{
  "type": "fight_alert",
  "event": {
    "schema_version": "1.0",
    "event_id": "fight-cam-001-20261212T001500Z",
    "camera_id": "CAM-001",
    "timestamp": "2026-12-12T00:15:00Z",
    "confidence": 0.94,
    "severity": "high",
    "status": "active",
    "received_at": "2026-12-12T00:15:01Z"
  },
  "timestamp": "2026-12-12T00:15:01Z"
}
```

Server messages:

| Message | When |
| --- | --- |
| `fight_alert` envelope | A new event was ingested. Duplicates are not re-broadcast. |
| `fight_update` envelope | `PATCH /api/v1/fights/{event_id}` changed the review state. |
| `{"type": "pong"}` | Reply to a client heartbeat. |
| `{"error": {"code": "unsupported_message", ...}}` | Reply to any other text or binary payload. |

The socket stays open after `unsupported_message`, so the client can send `ping`
again or keep receiving alerts. The only supported client message is `ping`,
after trimming whitespace and ignoring case.

Isolation and ordering:

- A global subscriber receives every new fight event.
- A camera subscriber receives only envelopes for that `camera_id`.
- Duplicate ingestion (`200`, `"duplicate": true`) produces no WebSocket alert.
- A failed send removes that socket and broadcast continues for healthy
  subscribers; a broken WebSocket never fails the REST request.

Close codes:

| Code | Reason | Meaning |
| --- | --- | --- |
| `1000` | - | Normal client or server close |
| `4404` | `unknown_camera` | Camera is not registered; the server accepts then closes immediately |

JavaScript example:

```javascript
const ws = new WebSocket("ws://127.0.0.1:8000/api/v1/ws/fights/CAM-001");

ws.onopen = () => {
  ws.send("ping");
};

ws.onmessage = (event) => {
  const message = JSON.parse(event.data);
  if (message.type === "pong") {
    console.log("heartbeat");
    return;
  }
  if (message.error) {
    console.warn(message.error.code, message.error.message);
    return;
  }
  console.log(message.type, message.event.event_id, message.event.severity);
};
```

---

## 9. Database notes

On startup, `init_db()` creates these SQLite tables when missing:

- `cameras`
- `camera_links`
- `alerts`
- `alert_actions`
- `tracking_frames`
- `camera_health_events`
- `fight_events`

The same tables and constraints exist in the PostgreSQL schema. Tracking frames
are stored with their tracks as a JSON array and indexed by camera and observation
time. Alerts are indexed by camera, status, event type and global ID. Fight events
are indexed by camera, status, severity and observation time; their
`involved_track_ids` and `bounding_boxes` are stored as JSON. The optional review
note is stored in `fight_events.review_note` for audit and is intentionally not
returned in `FightEventOut`.

The production schema adds sites, users, write functions, views, PostGIS geometry,
phase-2 replay and retention tables. Validate it with the command in section 11.

---

## 10. AI pipeline integration

### 10.1 Input format

`scripts/stream_ai_tracking.py` reads a JSONL file with one `TrackingFrameIngest`
object per line. A sample file is in `api/samples/final_tracking_output.jsonl`.

```jsonl
{"camera_id":"CAM-001","timestamp":"2026-10-27T12:00:00+00:00","frame_id":1,"frame_width":848,"frame_height":464,"tracks":[{"track_id":7,"bbox":[10.0,20.0,110.0,220.0],"confidence":0.92,"class_name":"person"}]}
```

### 10.2 Replay command

Start the API first, then run:

```powershell
cd graduation-project
python scripts/stream_ai_tracking.py --input api/samples/final_tracking_output.jsonl --fps 25 --ensure-camera
```

With authentication enabled and a test camera:

```powershell
$env:INGEST_API_KEY = "local-dev-secret"
python scripts/stream_ai_tracking.py --input api/samples/final_tracking_output.jsonl --api-key local-dev-secret --camera-id CAM-REPLAY --ensure-camera
```

### 10.3 CLI flags

| Flag | Default | Meaning |
| --- | --- | --- |
| `--input` | `api/samples/final_tracking_output.jsonl` | JSONL file with one frame per line |
| `--base-url` | `http://127.0.0.1:8000` | API base URL |
| `--api-key` | `INGEST_API_KEY` | Sent as `X-API-Key`; the environment variable is the fallback |
| `--camera-id` | value from the file | Overrides `camera_id` on every frame |
| `--fps` | `0` | Playback rate; `0` sends as fast as the API accepts |
| `--delay-ms` | - | Fixed delay between frames; mutually exclusive with `--fps` |
| `--retries` | `3` | Retries per frame after a connection error or HTTP `5xx` |
| `--retry-backoff-ms` | `200` | Delay before each retry |
| `--ensure-camera` | off | Registers a missing camera with `POST /api/v1/cameras` |

### 10.4 Failure behaviour

- A transient connection error or `5xx` is retried up to `--retries` times with
  `--retry-backoff-ms` between attempts.
- A frame is marked failed only after the retry budget is exhausted.
- A `5xx` on a single frame does not stop the replay.
- A connection that remains down stops the replay and prints the summary.
- Exit code `0` means every frame was accepted; a non-zero code means at least one
  frame failed or the API could not be reached.

### 10.5 Fight input format

`scripts/stream_ai_fights.py` reads a JSONL file with one fight record per line.
A sample file is in `api/samples/fight_events.sample.jsonl`. A line may be a
complete `FightEvent`, or a raw detector record that uses generation-time names:

```jsonl
{"camera_id":"CAM-001","timestamp":"2026-12-12T00:15:00Z","confidence":0.88,"track_ids":[7,12],"bboxes":[[412.5,188.0,530.0,702.0]]}
```

Normalization rules:

| Raw input | Normalized field | Rule |
| --- | --- | --- |
| `track_ids` | `involved_track_ids` | Copied when the target is absent; a scalar is wrapped in a list |
| `boxes` / `bboxes` | `bounding_boxes` | Copied; `[x1, y1, x2, y2]` arrays become box objects |
| missing `severity` | `severity` | Derived from confidence: `>= 0.9` critical, `>= 0.75` high, `>= 0.5` medium, otherwise low |
| missing `schema_version` | `schema_version` | Defaults to `"1.0"` |
| missing `event_id` | `event_id` | Generated deterministically from the record and its line position |
| missing `timestamp` | `timestamp` | Defaults to the current UTC time |

An already compliant `FightEvent` is passed through unchanged. Alias keys are
removed so the strict API contract does not reject extra fields.

### 10.6 Fight replay command

Start the API first, then run:

```powershell
cd graduation-project
python scripts/stream_ai_fights.py --input api/samples/fight_events.sample.jsonl
```

With authentication enabled and automatic camera registration:

```powershell
$env:INGEST_API_KEY = "local-dev-secret"
python scripts/stream_ai_fights.py --api-key local-dev-secret --ensure-cameras --interval 0.5
```

The sample covers `CAM-001`, `CAM-002` and `CAM-003`. The helper prints one line
per event and a final summary with accepted, duplicate and failed counts.

### 10.7 Fight CLI flags

| Flag | Default | Meaning |
| --- | --- | --- |
| `--input` | `api/samples/fight_events.sample.jsonl` | JSONL file with one fight event per line |
| `--base-url` | `http://127.0.0.1:8000` | API base URL |
| `--api-key` | `INGEST_API_KEY` | Sent as `X-API-Key`; the environment variable is the fallback |
| `--interval` | `0.0` | Delay between events in seconds; `0` sends as fast as the API accepts |
| `--max-retries` | `3` | Retries per event after a connection error or HTTP `5xx` |
| `--backoff-base` | `0.5` | Exponential backoff base in seconds; attempts wait 0.5, 1.0, 2.0, ... |
| `--ensure-cameras` | off | Registers missing cameras with `POST /api/v1/cameras` before streaming |

The tracking replay helper has no follow or tail mode, so the fight replay helper
also processes a fixed file per run and exits with a summary.

### 10.8 Fight failure behaviour

- A transient connection error or `5xx` is retried up to `--max-retries` times
  with exponential `--backoff-base` delays.
- An event is marked failed only after the retry budget is exhausted.
- A `5xx` on one event does not stop the replay.
- `401 invalid_api_key`, `404 unknown_camera` and `422 validation_error` are
  reported per event and the replay continues with the next event.
- A connection that remains down stops the replay and prints the summary without
  an unhandled traceback.
- Exit code `0` means every event was accepted or reported as a duplicate; a
  non-zero code means at least one event failed or the API could not be reached.

---

## 11. Verification and testing

### 11.1 Run the backend test suite

```powershell
cd graduation-project/backend
python -m pytest -o addopts="" --tb=short
```

Expected result:

```
217 passed
```

The suite covers the alert contract, camera registry, tracking API, fight
ingestion/history/review, AI fixture integration, fight pipeline normalization
and resilience, WebSocket fan-out, and the end-to-end multi-camera lifecycle.
### 11.2 Validate the PostgreSQL schema

```powershell
cd graduation-project
python -m pip install -r requirements-dev.txt
python scripts/validate_schema.py
```

Expected result:

```
29 checks passed.
```

This starts a throwaway PostgreSQL 16, applies the core schema, the seed and the
phase-2 schema, then asserts constraints, functions, views and indexes.

### 11.3 Manual live demo walkthrough

Start the API:

```powershell
cd graduation-project/backend
$env:ALERTS_DB_PATH = "data/alerts.db"
$env:INGEST_API_KEY = "local-dev-secret"
uvicorn app.main:app --reload --port 8000
```

In a second terminal:

```powershell
$headers = @{ "X-API-Key" = "local-dev-secret" }

Invoke-RestMethod -Method Get -Uri "http://127.0.0.1:8000/health"

Invoke-RestMethod -Method Get -Uri "http://127.0.0.1:8000/api/v1/cameras"

Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/v1/cameras" `
  -ContentType "application/json" -Body (@{
    camera_id = "CAM-DEMO"
    name = "Demo Camera"
    zone = "Lab"
    latitude = 30.0557
    longitude = 31.2786
    stream_path = "cam-demo"
    fps_target = 25
    is_active = $true
  } | ConvertTo-Json)

Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/v1/tracking/ingest" `
  -Headers $headers -ContentType "application/json" -Body (@{
    camera_id = "CAM-DEMO"
    timestamp = (Get-Date).ToUniversalTime().ToString("o")
    frame_id = 1
    frame_width = 1920
    frame_height = 1080
    tracks = @(@{
      track_id = 1
      bbox = @(10, 20, 110, 220)
      confidence = 0.92
      class_name = "person"
    })
  } | ConvertTo-Json -Depth 5)

Invoke-RestMethod -Method Get -Uri "http://127.0.0.1:8000/api/v1/tracking/CAM-DEMO/latest"
```

Then open Swagger at `http://127.0.0.1:8000/docs`, or use the WebSocket URL
`ws://127.0.0.1:8000/api/v1/ws/tracking/CAM-DEMO` from a browser console to see the
snapshot, send `ping`, and receive live frames.

Finally, replay the AI sample and confirm acceptance:

```powershell
cd graduation-project
python scripts/stream_ai_tracking.py --input api/samples/final_tracking_output.jsonl --api-key local-dev-secret --ensure-camera
```

Replay the fight sample and inspect the stored events:

```powershell
python scripts/stream_ai_fights.py --input api/samples/fight_events.sample.jsonl --api-key local-dev-secret --ensure-cameras

Invoke-RestMethod -Method Get -Uri "http://127.0.0.1:8000/api/v1/fights?status=active&limit=20"

Invoke-RestMethod -Method Patch -Uri "http://127.0.0.1:8000/api/v1/fights/fight-cam-001-20261212T001500Z" `
  -Headers @{ "X-User-Id" = "demo-operator" } -ContentType "application/json" `
  -Body (@{ status = "confirmed"; note = "manual review" } | ConvertTo-Json)
```

Connect to `ws://127.0.0.1:8000/api/v1/ws/fights` before ingesting to watch
`fight_alert` and `fight_update` envelopes arrive in real time.

---

## 12. Current scope and known gaps

- The runtime service uses SQLite; the PostgreSQL/PostGIS production schema is
  designed and validated but the API has not been switched to it.
- There is no tracking history endpoint, no pagination for tracking frames and no
  clip or snapshot file service.
- Fight history, filtering, review and live alerts are implemented; bulk export
  and a media retention policy are not part of this backend slice.
- Fight severity is supplied by the model or derived by the replay helper; the
  API stores it and does not recompute it.
- Authentication is a single shared API key for ingestion. JWT login and role-based
  access control belong to a later phase.
- Face recognition is intentionally out of scope; tracking stores appearance and
  bounding boxes only.
- MediaMTX, MinIO and the dashboard are separate modules and are not part of this
  backend service.
