# API contract - Sprint 1 (alerts, cameras, tracking & fights)

**Base URL (local):** `http://127.0.0.1:8000`
**Version:** `0.1.0-sprint1` | **Prefix:** `/api/v1`
**Machine-readable spec:** `api/openapi.json` (also served at `/openapi.json`, Swagger UI at `/docs`)

This document is the contract between the **AI services / health monitor** (producers),
the **backend**, and the **React dashboard** (consumer). Any change to a field name,
type or status code is a breaking change and must be agreed by the team first.

---

## 1. Conventions

| Topic | Rule |
| --- | --- |
| Encoding | JSON, `Content-Type: application/json`, UTF-8 |
| Timestamps | ISO-8601 **with offset**, UTC preferred (`2026-10-27T14:32:10.123Z`). Naive timestamps are rejected. Responses are always UTC and end in `Z`. |
| Precision | Milliseconds are enough; the DB keeps microseconds. |
| `confidence` | Float in `[0.0, 1.0]` with 3 decimals. **Not** a percentage. Rule-based events send `1.0`. |
| IDs | For alerts, `event_id` and `camera_id` are the only identifiers clients need; `global_id` and `track_id` are optional strings. Tracking uses a required local `track_id` (int or string) plus an optional `global_id`. |
| Idempotency | `event_id` is the idempotency key. Re-posting the same event returns `200` with `duplicate: true` and changes nothing. |
| Casing | `snake_case` everywhere (matches Python, PostgreSQL and the AI team's code). |
| Time zone | All stored and returned times are UTC. The dashboard converts to local time. |

---

## 2. Authentication

Sprint 1 uses a **shared secret** so ingestion is not open by accident:

```
X-API-Key: <INGEST_API_KEY>
```

The check is **disabled** when `INGEST_API_KEY` is not set (local development default).
Sprint 2 replaces it with **JWT + RBAC** (`Authorization: Bearer <token>`), and the
`X-User-Id` header below with the JWT `sub` claim.

Operator decisions currently accept an optional `X-User-Id` header (defaults to
`demo-operator` in the spike). In the production schema a decision must reference
a real `users.user_id`, and Sprint 2 replaces the header with the JWT `sub` claim.

---

## 3. Error envelope

Every non-2xx response has this shape, so the dashboard can branch on `code`:

```json
{
  "error": {
    "code": "unknown_camera",
    "message": "Camera 'CAM-999' is not registered or is disabled. Register it with POST /api/v1/cameras first.",
    "details": { "camera_id": "CAM-999" }
  }
}
```

`details` is optional (object or list). Validation errors use a list:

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

| `code` | HTTP | When |
| --- | --- | --- |
| `validation_error` | 400 | Body/query does not match the schema (bad enum, confidence out of range, naive timestamp, future timestamp, `status != new` on create, empty or whitespace-only required string fields) |
| `unknown_camera` | 400 | `camera_id` does not exist or `is_active = false` |
| `invalid_api_key` | 401 | `INGEST_API_KEY` configured and header missing/wrong |
| `alert_not_found` | 404 | Unknown `event_id` |
| `invalid_status_transition` | 409 | Alert already `confirmed`/`dismissed` |
| `camera_already_exists` | 409 | Duplicate `camera_id` |
| `not_found` / `method_not_allowed` | 404 / 405 | Unknown route or verb |
| `internal_error` | 500 | Unexpected failure (logged with a stack trace) |
| `database_unavailable` | 503 | Database operational error; the client should retry with backoff |

> Why `400` and not `422` for an unknown camera? The request targets the *alerts
> collection*, which exists. The **body** references a camera that cannot be
> resolved, which is a semantic validation failure - same category as a bad enum.

---

## 4. `POST /api/v1/alerts` - the Sprint-1 deliverable

Accepts **one** alert. Independent of the models: anything that can produce JSON can
call it (a Python script, `curl`, the health monitor, a future Kafka consumer).

### Request body

| Field | Type | Required | Rules |
| --- | --- | --- | --- |
| `event_id` | UUID string | yes | v4/v7, unique, immutable, used for retries |
| `event_type` | enum | yes | `fight`, `smoking`, `camera_disconnected`, `camera_frozen`, `person_handoff` |
| `camera_id` | string | yes | 1-64 chars, must exist and be active |
| `timestamp` | ISO-8601 datetime | yes | Must include an offset; at most 5 minutes in the future (clock-skew guard) |
| `confidence` | number | yes | `0.0` to `1.0` |
| `track_id` | string | no | ByteTrack local ID, <= 64 chars |
| `global_id` | string | no | Cross-camera ID (`GID-000123`), <= 64 chars |
| `clip_uri` | string | no | `s3://...` or `file://...`, <= 1024 chars. **Optional this sprint** |
| `snapshot_uri` | string | no | Snapshot/thumbnail URI captured at detection time, <= 1024 chars. **Optional this sprint** |
| `reason` | string | no | Explainable text for the operator, <= 500 chars |
| `status` | enum | no | Only `"new"` is accepted; defaults to `"new"` |

Unknown fields are rejected (`extra="forbid"`) so a typo cannot silently drop data.
`clip_uri` is the only conditional field: when the AI service already wrote the clip
to MinIO it sends the URI, otherwise it sends `null` and the dashboard shows a
placeholder. `person_handoff` alerts usually have no clip.

### Example request

```http
POST /api/v1/alerts HTTP/1.1
Host: 127.0.0.1:8000
Content-Type: application/json
X-API-Key: local-dev-key

{
  "event_id": "8f14e45f-ceea-4a67-9d2b-1b7c1e2f3a41",
  "event_type": "fight",
  "camera_id": "CAM-002",
  "timestamp": "2026-10-27T14:32:10.123Z",
  "confidence": 0.87,
  "track_id": "trk-12",
  "global_id": "GID-000001",
  "clip_uri": "s3://surveillance-alerts/2026/10/27/CAM-002/8f14e45f.mp4",
  "snapshot_uri": "s3://surveillance-alerts/2026/10/27/CAM-002/8f14e45f-snapshot.jpg",
  "reason": "two persons, high motion energy for 3 consecutive seconds"
}
```

### `201 Created`

```json
{
  "event_id": "8f14e45f-ceea-4a67-9d2b-1b7c1e2f3a41",
  "status": "new",
  "duplicate": false,
  "received_at": "2026-10-27T19:03:34.750250Z"
}
```

`received_at` is server time (when the row was written); `timestamp` in the request is
**detection** time. Keeping both lets us measure ingestion latency.

### `200 OK` - retry detected

Same body with `"duplicate": true` and the original `received_at`. The stored alert is
not modified. Producers can retry freely.

### `400 Bad Request` - unknown camera

```json
{
  "error": {
    "code": "unknown_camera",
    "message": "Camera 'CAM-999' is not registered or is disabled. Register it with POST /api/v1/cameras first.",
    "details": { "camera_id": "CAM-999" }
  }
}
```

### `400 Bad Request` - schema violation

```json
{
  "error": {
    "code": "validation_error",
    "message": "Request validation failed.",
    "details": [{ "field": "confidence", "message": "Input should be less than or equal to 1" }]
  }
}
```

### Producer rules (for the AI team)

1. **One row per real occurrence.** Do not emit an alert per frame; use the agreed
   debounce (e.g. smoking: 3 consecutive detections).
2. **`event_id` = UUIDv4 generated at detection time.** On retry, reuse the same value;
   never regenerate it.
3. **`timestamp` = detection time**, not upload time, and always with `Z`/offset.
4. **`confidence` in `[0,1]`**, rounded to 3 decimals.
5. **`track_id` is camera-local.** Two cameras will produce the same `track_id`; it is
   only meaningful together with `camera_id` and a time window.
6. **`global_id` may be missing.** Send the alert anyway; the tracker can enrich later
   (PATCH is not in this sprint, so send what you have).
7. **Clip upload is best-effort.** Send the alert first, upload the clip, and update the
   URI in Sprint 2. Never block the alert on a MinIO write.

---

## 5. `GET /api/v1/alerts` - dashboard feed

Newest first, joined with the camera name and zone.

| Query param | Type | Default | Notes |
| --- | --- | --- | --- |
| `status` | `new \| confirmed \| dismissed` | all | Operator queue = `status=new` |
| `event_type` | enum | all | |
| `camera_id` | string | all | |
| `global_id` | string | all | "Show me everything GID-000123 did" |
| `from` | ISO-8601 | - | `occurred_at >= from` (inclusive) |
| `to` | ISO-8601 | - | `occurred_at <= to` (inclusive) |
| `min_confidence` | float 0..1 | - | Hide weak detections |
| `limit` | int 1..200 | 50 | |
| `offset` | int >= 0 | 0 | |

```json
{
  "items": [
    {
      "event_id": "8f14e45f-ceea-4a67-9d2b-1b7c1e2f3a41",
      "event_type": "fight",
      "camera_id": "CAM-002",
      "camera_name": "Main Corridor",
      "zone": "Building A",
      "timestamp": "2026-10-27T14:32:10.123000Z",
      "confidence": 0.87,
      "track_id": "trk-12",
      "global_id": "GID-000001",
      "clip_uri": "s3://surveillance-alerts/2026/10/27/CAM-002/8f14e45f.mp4",
      "snapshot_uri": "s3://surveillance-alerts/2026/10/27/CAM-002/8f14e45f-snapshot.jpg",
      "reason": "two persons, high motion energy for 3 consecutive seconds",
      "status": "confirmed",
      "status_by": "USER-001",
      "status_at": "2026-10-27T19:03:34.810210Z",
      "received_at": "2026-10-27T19:03:34.750250Z"
    }
  ],
  "total": 1,
  "limit": 1,
  "offset": 0
}
```

`total` is the count **before** pagination, so the dashboard can render "1-50 of 231".

## 6. `GET /api/v1/alerts/{event_id}`

Returns one `AlertOut` object (same shape as an item above) or `404 alert_not_found`.

## 7. `PATCH /api/v1/alerts/{event_id}/status` - operator decision

```json
{ "status": "confirmed", "note": "operator reviewed the clip" }
```

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `status` | `confirmed \| dismissed` | yes | `new` is not a valid target |
| `note` | string <= 500 | no | Stored in the audit log |

* `200` -> updated `AlertOut` with `status_by` and `status_at`.
* `404` -> `alert_not_found`.
* `409` -> `invalid_status_transition` when the alert is already decided.

The decision writes an `alert_actions` row (append-only audit + human-in-the-loop
training label). A decision is final in Sprint 1.

## 8. Cameras

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/v1/cameras` | Map pins, camera grid, status panel |
| `POST` | `/api/v1/cameras` | Register a camera (demo helper until the admin UI exists) |

```json
POST /api/v1/cameras
{
  "camera_id": "CAM-010",
  "name": "Library Entrance",
  "zone": "Library",
  "latitude": 30.0568,
  "longitude": 31.2798,
  "stream_path": "cam-010",
  "fps_target": 15
}
```

`201` returns the camera with `status: "unknown"` and `is_active: true`.
`409 camera_already_exists` on a duplicate ID. Coordinates are validated to be on Earth.
`site_id` is set by the server (default `BUC-MAIN`) until the multi-site UI exists;
the client does not send it yet.

## 9. Tracking data (FR-09 / FR-10)

Appearance-only tracking: bounding boxes and temporary IDs. There is no facial
recognition, no name and no biometric template anywhere in this contract.

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/api/v1/tracking/ingest` | The AI pipeline posts one validated frame |
| `GET` | `/api/v1/tracking/{camera_id}/latest` | Dashboard/WebSocket bootstrap: last frame for one camera |

The standalone contract is `api/tracking.schema.json`, generated from the same
Pydantic models by `scripts/export_tracking_schema.py`. Tracking validation errors
return **`422`**; the alert endpoints keep `400` (see section 4).

### Request body

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `camera_id` | string <= 64 | yes | Must exist in `cameras`; otherwise `404 unknown_camera` |
| `timestamp` | ISO-8601 with offset | yes | Normalised to UTC; naive or unparseable values -> `422` |
| `frame_id` | int >= 0 | no | Frame counter reported by the AI pipeline |
| `frame_width` | int > 0 | no | When present, every box must fit inside the width |
| `frame_height` | int > 0 | no | When present, every box must fit inside the height |
| `tracks` | array of objects | no | Default `[]`, one object per person |

Each object in `tracks`:

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `track_id` | int or string | yes | ByteTrack ID, unique only inside one camera and time window |
| `global_id` | string <= 64 or `null` | no | Temporary cross-camera ID from re-identification |
| `bbox` | array of 4 numbers | yes | `[x1, y1, x2, y2]` in pixels; `x1,y1 >= 0`, `x2 > x1`, `y2 > y1` |
| `confidence` | float in `[0.0, 1.0]` | yes | Person detection confidence |
| `class_name` | string <= 64 | no | Default `"person"` |

### Example request

```json
POST /api/v1/tracking/ingest
{
  "camera_id": "CAM-001",
  "timestamp": "2026-10-27T14:32:10.123Z",
  "frame_id": 1542,
  "frame_width": 1920,
  "frame_height": 1080,
  "tracks": [
    {
      "track_id": 7,
      "global_id": "GID-000001",
      "bbox": [412.5, 188.0, 530.0, 702.0],
      "confidence": 0.93,
      "class_name": "person"
    }
  ]
}
```

### `201 Created`

```json
{
  "status": "accepted",
  "camera_id": "CAM-001",
  "timestamp": "2026-10-27T14:32:10.123000Z",
  "tracks_received": 1
}
```

The frame is written to `tracking_frames` and cached in memory per camera, so the
WebSocket layer (Sprint 2) can read it without a database round trip.

### `GET /api/v1/tracking/{camera_id}/latest`

Returns the newest validated frame for the camera, or the one in memory when it
is newer than the database copy.

```json
{
  "camera_id": "CAM-001",
  "timestamp": "2026-10-27T14:32:10.123000Z",
  "frame_id": 1542,
  "frame_width": 1920,
  "frame_height": 1080,
  "tracks": [
    {
      "track_id": 7,
      "global_id": "GID-000001",
      "bbox": [412.5, 188.0, 530.0, 702.0],
      "confidence": 0.93,
      "class_name": "person"
    }
  ],
  "received_at": "2026-10-27T14:32:10.350000Z"
}
```

| Status | Code | When |
| --- | --- | --- |
| `401` | `invalid_api_key` | `X-API-Key` missing or wrong while `INGEST_API_KEY` is set |
| `404` | `unknown_camera` | `camera_id` is not registered or is disabled |
| `404` | `tracking_not_found` | Camera exists but no frame has been ingested yet |
| `422` | `validation_error` | Invalid bbox, confidence, missing field or naive timestamp |
| `503` | `database_unavailable` | Database operational error; retry the request with backoff |

### `WS /api/v1/ws/tracking/{camera_id}` - live frames

WebSocket endpoint for the dashboard live view and the WebSocket bootstrap.

| Topic | Rule |
| --- | --- |
| Protocol | `WS /api/v1/ws/tracking/{camera_id}` (no `X-API-Key`; same read model as `GET .../latest`) |
| Initial message | On a valid camera, the server sends the latest `TrackingFrameOut` immediately if one exists |
| Live messages | Every accepted ingest that replaces the latest frame is pushed to all subscribers of that camera as one JSON text message |
| Heartbeat | Client sends `ping` (trimmed, case-insensitive); the server replies with `{"type": "pong"}` |
| Unsupported message | Any other text or binary payload gets the structured `unsupported_message` error; the socket stays open |
| Reconnect | A new connection immediately receives the latest cached `TrackingFrameOut` when one exists |
| Out-of-order frames | Stored but not pushed; they do not replace the latest frame |
| Isolation | Messages are only delivered to subscribers of the same `camera_id` |
| Client close | The server unregisters the socket with no side effects |

Each tracking push has exactly the `TrackingFrameOut` shape shown above;
heartbeat and error replies use the separate shapes below. Close codes:

| Code | Reason | When |
| --- | --- | --- |
| `1000` | - | Normal client or server close |
| `4404` | `unknown_camera` | `camera_id` is not registered; the server accepts then closes immediately |

Heartbeat and error replies are ordinary JSON text messages:

```json
{"type": "pong"}
```

```json
{
  "error": {
    "code": "unsupported_message",
    "message": "Send 'ping' for heartbeat; tracking frames are server-pushed."
  }
}
```

The socket remains open after the `unsupported_message` reply, so the client can
send `ping` again or keep receiving live frames. On a reconnect, the server sends
the newest cached frame before any new live frame, which lets the dashboard
recover its state without calling `GET /api/v1/tracking/{camera_id}/latest`.

```javascript
const ws = new WebSocket("ws://127.0.0.1:8000/api/v1/ws/tracking/CAM-001");
ws.onopen = () => ws.send("ping");
ws.onmessage = (event) => {
  const message = JSON.parse(event.data);
  if (message.type === "pong") {
    console.log("heartbeat");
    return;
  }
  console.log(message.frame_id, message.tracks.length);
};
```

### AI pipeline integration (BE-7)

The AI team's `TrackingJSONFormatter` writes `final_tracking_output.jsonl`. Each
line is one complete frame and already has the body shape accepted by
`POST /api/v1/tracking/ingest`:

```json
{"camera_id": "CAM-001", "timestamp": "2026-12-02T00:01:44.221Z", "frame_id": 1, "frame_width": 848, "frame_height": 464, "tracks": [{"track_id": 1, "global_id": null, "bbox": [628.063, 142.002, 771.333, 464.0], "confidence": 0.918, "class_name": "person"}]}
```

`scripts/stream_ai_tracking.py` replays such a file in order. It uses only the
standard library, so it runs next to the API without extra packages.

```powershell
cd graduation-project
python scripts/stream_ai_tracking.py --input api/samples/final_tracking_output.jsonl --fps 25 --ensure-camera
```

| Option | Default | Meaning |
| --- | --- | --- |
| `--input` | `api/samples/final_tracking_output.jsonl` | JSONL file with one `TrackingFrameIngest` per line |
| `--base-url` | `http://127.0.0.1:8000` | API base URL |
| `--api-key` | `INGEST_API_KEY` | Sent as `X-API-Key`; the environment variable is used when the flag is absent |
| `--camera-id` | from the file | Overrides `camera_id` on every frame, useful for a test camera |
| `--fps` | `0` | Playback rate; `0` sends as fast as the API accepts |
| `--delay-ms` | - | Fixed delay between frames; `0` sends as fast as possible |
| `--retries` | `3` | Retries per frame after a transient connection error or HTTP `5xx` |
| `--retry-backoff-ms` | `200` | Delay before each retry |
| `--ensure-camera` | off | Registers a missing camera through `POST /api/v1/cameras` |

Before streaming, the script reads `GET /api/v1/cameras` and stops with a clear
message when the target camera is missing or disabled. `--ensure-camera` adds a
missing camera (`AI Replay <camera_id>`, zone `Replay`) and continues. Every frame
prints its index, `frame_id`, track count and HTTP status; the last lines are the
accepted, failed and throughput totals. A non-zero exit code means at least one
frame was rejected or the API could not be reached.

Transient connection failures and HTTP `5xx` responses are retried up to
`--retries` times with `--retry-backoff-ms` between attempts. A frame is marked
failed only after those retries are exhausted. A `5xx` frame does not stop the
replay; a connection that is still down stops it with the summary so the operator
can restart from the same file.

The replay also drives the live feed. Connect a WebSocket client to
`ws://127.0.0.1:8000/api/v1/ws/tracking/CAM-001`, then run the script in another
terminal. Accepted frames arrive as `TrackingFrameOut` messages in the same order
as the file, so the dashboard can be checked without the real pipeline.

The integration tests in `backend/tests/test_ai_tracking_integration.py` use a
six-frame fixture taken from the AI output format. They assert that every frame
is accepted with `201`, that the WebSocket receives the same frames in order, and
that `GET /api/v1/tracking/CAM-001/latest` returns the final frame with its track
IDs and bounding boxes unchanged.

## 10. Fight events (F3.1 contract)

Fight events are first-class detection events with their own lifecycle, review
state and live alert stream. Ingestion and persistence are implemented by the
F4 tasks; the list, review and live WebSocket routes described below are the
remaining follow-up work.

The standalone schema is [`api/fight.schema.json`](../api/fight.schema.json). It
is Draft 2020-12 and uses the same error envelope and authentication rules as the
alerts and tracking contracts. Valid samples live in
[`api/samples/fight_event.sample.json`](../api/samples/fight_event.sample.json),
[`api/samples/fight_events.sample.jsonl`](../api/samples/fight_events.sample.jsonl)
and [`api/samples/fight_ws_alert.sample.json`](../api/samples/fight_ws_alert.sample.json).
`api/samples/fight_event.invalid.json` is the negative fixture used by the
validator and the contract tests.

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/api/v1/fights/ingest` | The AI pipeline posts one fight event |
| `GET` | `/api/v1/fights` | List and filter fight events, newest first |
| `GET` | `/api/v1/fights/{event_id}` | Read one fight event |
| `PATCH` | `/api/v1/fights/{event_id}` | Confirm, dismiss or resolve a fight event |
| `WS` | `/api/v1/ws/fights` | Live fight alerts for every camera |
| `WS` | `/api/v1/ws/fights/{camera_id}` | Live fight alerts for one camera |

### Request body

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `schema_version` | string matching `^\d+\.\d+$` | yes | Contract version; current value `"1.0"` |
| `event_id` | string <= 128 | yes | Producer-generated unique identifier; the idempotency key |
| `camera_id` | string matching `^CAM-[A-Za-z0-9_-]+$` | yes | Must exist in `cameras`; otherwise `404 unknown_camera` |
| `timestamp` | ISO-8601 with offset | yes | Detection time, normalised to UTC; naive values -> `422` |
| `start_time` | ISO-8601 with offset or `null` | no | Start of the fight window |
| `end_time` | ISO-8601 with offset or `null` | no | End of the fight window |
| `frame_id` | int >= 0 or `null` | no | Triggering or peak frame index |
| `confidence` | float in `[0.0, 1.0]` | yes | Model fight probability; not a percentage |
| `severity` | enum | yes | `low`, `medium`, `high`, `critical` |
| `status` | enum | no | `active` (default), `confirmed`, `dismissed`, `resolved` |
| `involved_track_ids` | array of int or string | no | Track IDs of the people involved; default `[]` |
| `bounding_boxes` | array of objects | no | Evidence boxes; default `[]` |
| `clip_url` | string <= 1024 or `null` | no | Evidence video clip path or URI |
| `snapshot_url` | string <= 1024 or `null` | no | Evidence snapshot path or URI |
| `metadata` | object or `null` | no | Extra model diagnostics such as `model_name`, `fps`, `duration_sec` |

Each object in `bounding_boxes`:

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `x1`, `y1`, `x2`, `y2` | number >= 0 | yes | Pixel coordinates; `x2 > x1` and `y2 > y1` |
| `track_id` | int or string or `null` | no | Track ID associated with this box |
| `confidence` | float in `[0.0, 1.0]` or `null` | no | Per-box detection confidence |

Unknown top-level fields are rejected (`additionalProperties: false`). Unknown
keys inside `metadata` are allowed for forward compatibility.

### Example request

```json
POST /api/v1/fights/ingest
X-API-Key: local-dev-key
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

### `201 Created`

```json
{
  "status": "accepted",
  "event_id": "fight-cam-001-20261212T001500Z",
  "camera_id": "CAM-001",
  "duplicate": false,
  "received_at": "2026-12-12T00:15:01Z"
}
```

Re-posting the same `event_id` is idempotent: the server returns `200` with
`"duplicate": true`, keeps the original record and does not emit a second live
alert.

| Status | Code | When |
| --- | --- | --- |
| `401` | `invalid_api_key` | `X-API-Key` missing or wrong while `INGEST_API_KEY` is set |
| `404` | `unknown_camera` | `camera_id` is not registered or is disabled |
| `422` | `validation_error` | Missing field, bad enum, confidence outside `[0,1]`, naive timestamp, invalid bbox or unknown field |

Every error uses the envelope from section 3. The validation error `details` list
identifies the offending field.

### `GET /api/v1/fights`

Returns a page of fight events, newest first:

```json
{
  "items": [],
  "total": 0,
  "limit": 50,
  "offset": 0
}
```

| Query filter | Type | Notes |
| --- | --- | --- |
| `camera_id` | string | Exact camera match |
| `status` | enum | `active`, `confirmed`, `dismissed` or `resolved` |
| `severity` | enum | `low`, `medium`, `high` or `critical` |
| `min_confidence` | float in `[0.0, 1.0]` | Only events at or above this confidence |
| `from` | ISO-8601 with offset | Lower bound on `timestamp`, inclusive |
| `to` | ISO-8601 with offset | Upper bound on `timestamp`, inclusive |
| `limit` | int 1-200 | Page size, default `50` |
| `offset` | int >= 0 | Page offset, default `0` |

Each item has the `FightEventOut` shape: the ingestion fields plus `received_at`
and the optional review fields `reviewed_by` and `reviewed_at`.

### `GET /api/v1/fights/{event_id}`

Returns one `FightEventOut`. A missing event returns `404 fight_not_found`.

### `PATCH /api/v1/fights/{event_id}`

Updates the review state. The operator identity is taken from the optional
`X-User-Id` header, matching the alert decision endpoint.

```json
{
  "status": "confirmed",
  "note": "operator reviewed the clip"
}
```

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `status` | enum | yes | `confirmed`, `dismissed` or `resolved` |
| `note` | string <= 500 or `null` | no | Review note stored with the decision |

The response is the updated `FightEventOut`; the server sets `reviewed_by` and
`reviewed_at`. Only an `active` event can be reviewed: `confirmed`, `dismissed`
and `resolved` are final states. A review update also pushes a `fight_update`
WebSocket envelope.

| Status | Code | When |
| --- | --- | --- |
| `404` | `fight_not_found` | `event_id` does not exist |
| `409` | `invalid_status_transition` | The event is already in that final state |
| `422` | `validation_error` | Unknown status, body field or note that is too long |

### `WS /api/v1/ws/fights` and `WS /api/v1/ws/fights/{camera_id}`

Both endpoints push the same envelope. The global endpoint receives every fight
alert; the camera endpoint receives only alerts for that `camera_id`.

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

| Topic | Rule |
| --- | --- |
| Message type | `fight_alert` for a new event, `fight_update` after a review change |
| Payload | Always one complete `FightEventOut` inside `event` |
| Heartbeat | Client sends `ping` (trimmed, case-insensitive); server replies `{"type": "pong"}` |
| Unsupported message | Any other text or binary payload gets `{"error":{"code":"unsupported_message",...}}`; the socket stays open |
| Camera isolation | `/ws/fights/{camera_id}` only receives envelopes whose `event.camera_id` matches |
| Unknown camera | The camera endpoint accepts then closes with `4404` / `unknown_camera` |
| Normal close | `1000` |

```javascript
const ws = new WebSocket("ws://127.0.0.1:8000/api/v1/ws/fights/CAM-001");
ws.onopen = () => ws.send("ping");
ws.onmessage = (event) => {
  const message = JSON.parse(event.data);
  if (message.type === "pong") {
    console.log("heartbeat");
    return;
  }
  console.log(message.type, message.event.event_id, message.event.severity);
};
```

## 11. Meta

| Method | Path | Returns |
| --- | --- | --- |
| `GET` | `/health` | `{"status":"ok","database":"ok","version":"..."}` |
| `GET` | `/` | Service banner + endpoint list |
| `GET` | `/docs` | Swagger UI (interactive) |

## 12. curl examples

```bash
# 1. Post an alert
curl -X POST http://127.0.0.1:8000/api/v1/alerts \
  -H "Content-Type: application/json" \
  -d @api/samples/create_alert_fight.json

# 2. Read the operator queue
curl "http://127.0.0.1:8000/api/v1/alerts?status=new&limit=20"

# 3. Confirm it
curl -X PATCH http://127.0.0.1:8000/api/v1/alerts/8f14e45f-ceea-4a67-9d2b-1b7c1e2f3a41/status \
  -H "Content-Type: application/json" \
  -H "X-User-Id: USER-001" \
  -d "{\"status\":\"confirmed\",\"note\":\"checked the clip\"}"

# 4. Frozen camera event (no clip)
curl -X POST http://127.0.0.1:8000/api/v1/alerts \
  -H "Content-Type: application/json" \
  -d @api/samples/create_alert_camera_frozen.json

# 5. Post a tracking frame
curl -X POST http://127.0.0.1:8000/api/v1/tracking/ingest \
  -H "Content-Type: application/json" \
  -H "X-API-Key: local-dev-key" \
  -d @api/samples/tracking_ingest_request.json

# 6. Latest tracking frame for a camera
curl http://127.0.0.1:8000/api/v1/tracking/CAM-001/latest
```

## 13. Deliberately out of scope for Sprint 1

| Not included | Planned |
| --- | --- |
| JWT login, refresh tokens, RBAC enforcement | Sprint 2 (`/auth/login`, `POST /users`) |
| WebSocket push of new alerts | Sprint 2 (`/ws/alerts`, event bus) |
| Clip upload endpoint (`multipart`) and presigned MinIO URLs | Sprint 2 |
| Alert enrichment after re-identification | Sprint 2 (`PATCH /alerts/{id}` for `global_id`) |
| Camera graph CRUD (`/cameras/{id}/links`) | Sprint 2, needed by Pipeline B |
| Retention/purge jobs, GDPR export | Sprint 3 |
| Realtime camera health thresholds from the DB | Sprint 2 (currently config/env) |
