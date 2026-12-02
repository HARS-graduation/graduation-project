# HORUS — Task 3: Single-Camera Tracking

**Status:** Tasks 3.1–3.5 completed and locally tested.

## 1. Overview

This module implements the single-camera person tracking component of the HORUS project, including tracker initialization, detection association, track lifecycle management, detector integration, and backend-compatible JSON output.

The final pipeline integrates Rahaf's person detection module, Mahmoud's BoT-SORT configuration, and Mohamed Gehad's tracking API schema.

## 2. Completed Tasks

| Task | Description | Status |
|---|---|---|
| 3.1 | Tracker Setup | Completed |
| 3.2 | Association & Lifecycle Management | Completed |
| 3.3 | Tracking JSON Output | Completed |
| 3.4 | Detector-Tracker Integration | Completed |
| 3.5 | Final Tracking Pipeline | Completed |

## 3. Pipeline Architecture

```text
VideoSource
    ↓
PersonDetector (YOLO11m)
    ↓
FrameDetections
    ↓
PersonTracker (BoT-SORT)
    ↓
TrackLifecycleManager
    ↓
TrackingJSONFormatter
    ↓
Validated Tracking JSON
```

## 4. Final Configuration

| Parameter | Value |
|---|---|
| Detector | YOLO11m |
| Detector Confidence | 0.20 |
| NMS IoU | 0.50 |
| Image Size | 640 |
| Target Class | Person (0) |
| Minimum Box Height Filter | Disabled |
| Tracker | BoT-SORT |
| ReID | Disabled |
| Track High Threshold | 0.25 |
| Track Low Threshold | 0.10 |
| New Track Threshold | 0.25 |
| Match Threshold | 0.80 |
| Track Buffer | 90 |
| GMC Method | sparseOptFlow |
| Ultralytics Version | 8.4.224 |

### Configuration History

Tasks 3.1 and 3.2 used a detector confidence threshold of 0.25 during initial development.

The integrated and final pipelines use 0.20 following the person detection integration.

Mahmoud's original tracker configuration remains unchanged. Historical experiment results are preserved.

## 5. Experimental Results

The pipeline was evaluated using a local copy of the palace video containing 326 frames at 848 × 464 resolution and 30 FPS.

| Metric | Task 3.1 | Task 3.2 | Task 3.4 | Task 3.5 |
|---|---:|---:|---:|---:|
| Processed Frames | 326 | 326 | 326 | 326 |
| Tracking Records | 3241 | 3293 | 3347 | 3347 |
| Unique Track IDs | 36 | 38 | 40 | 40 |
| Detector Confidence | 0.25 | 0.25 | 0.20 | 0.20 |
| Processing FPS | 19.08 | — | 21.47 | 30.87 |

The initial Task 3.1 experiment applied a minimum bounding box height filter of 80 pixels. Later experiments were performed without this filter.

Performance measurements were collected under different execution conditions and should not be interpreted as a controlled benchmark.

## 6. Track Lifecycle Management

The lifecycle manager records the following events:

- NEW: A track ID appears for the first time.
- ACTIVE: A previously initialized or recovered track becomes active.
- LOST: A previously observed track is missing.
- RECOVERED: A lost track reappears with the same ID.
- REMOVED: A track exceeds the configured missing-frame buffer.

### Lifecycle Results

| Event | Task 3.2 | Integrated Pipeline (3.4) |
|---|---:|---:|
| NEW | 38 | 40 |
| ACTIVE | 96 | 73 |
| LOST | 89 | 65 |
| RECOVERED | 59 | 33 |
| REMOVED | 17 | 17 |
| Total | 299 | 228 |

The lifecycle manager observes tracker output IDs rather than exposing the internal BoT-SORT lifecycle states.

The reduction in observed LOST events does not independently establish an improvement in ID-switch metrics.

## 7. Final Pipeline Results

| Metric | Result |
|---|---:|
| Processed Frames | 326 |
| Tracking Records | 3347 |
| Unique Track IDs | 40 |
| Lifecycle Events | 228 |
| Processing Time | 10.56 seconds |
| Processing Speed | 30.87 FPS |
| JSON Schema Validation Errors | 0 |
| Duplicate IDs Within Frames | 0 |
| Invalid Track IDs | 0 |

Unique track IDs represent tracker identities, not necessarily the exact number of distinct physical people.

## 8. Validation and Testing

The following local validation checks were performed:

- Track lifecycle unit tests.
- Reusable tracking module test.
- Final pipeline smoke test.
- Full video coverage.
- JSON schema validation.
- Frame sequence validation.
- Timestamp validation.
- Bounding box validation.
- Confidence validation.
- Track ID validation.
- Empty-frame output validation.

Backend HTTP ingestion and live-stream performance have not yet been tested.

## 9. Reusable Python Modules

| File | Purpose |
|---|---|
| `integrated_tracker.py` | Combines PersonTracker and TrackLifecycleManager |
| `tracking_json.py` | Formats and validates tracking JSON |
| `tracking_pipeline.py` | Executes the complete tracking pipeline |

Place these three modules inside the existing `person_detection/` package.

### Dependencies

```bash
pip install ultralytics==8.4.224 lap pandas jsonschema
```

The existing detection package, tracker YAML, YOLO11m weights, and tracking JSON schema are also required.

## 10. Handoff to Rahaf — Task 2.5

Use `integrated_tracker.py` to integrate tracking and lifecycle management into the person detection pipeline.

```python
from person_detection.integrated_tracker import IntegratedTracker

tracker = IntegratedTracker("botsort_noreid_90.yaml")

# Inside the existing frame loop
detections = detector.detect(frame)
tracks = tracker.update(detections, frame.image)
```

Access lifecycle information using:

```python
tracker.lifecycle.events
tracker.lifecycle.tracks
```

Reset the tracker before starting a new independent video or tracking session:

```python
tracker.reset()
```

Use one tracker instance per camera/session.

## 11. Handoff to Mohamed Gehad — Backend Integration

The tracking output conforms to `TrackingFrameIngest` defined in `tracking.schema.json`.

Target endpoint:

```http
POST /api/v1/tracking/ingest
```

Example payload:

```json
{
  "camera_id": "CAM-001",
  "timestamp": "2026-12-02T10:00:00.000Z",
  "frame_id": 1,
  "frame_width": 848,
  "frame_height": 464,
  "tracks": [
    {
      "track_id": 1,
      "global_id": null,
      "bbox": [100.0, 120.0, 220.0, 400.0],
      "confidence": 0.92,
      "class_name": "person"
    }
  ]
}
```

The example values are illustrative.

- Bounding boxes use XYXY pixel coordinates.
- Track IDs are local to the camera and tracking session.
- Global IDs remain null until cross-camera association is performed.
- Empty frames contain an empty tracks array.
- No facial recognition or biometric data is included.
- Lifecycle events are stored separately from API payloads.

Each API request must contain one frame payload. The JSONL output provides one payload per line.

Actual HTTP ingestion requires a running backend, a registered camera ID, and API authentication when configured.

## 12. Running the Final Pipeline

```python
from person_detection.tracking_pipeline import TrackingPipeline

pipeline = TrackingPipeline(
    tracker_yaml="botsort_noreid_90.yaml",
    schema_path="tracking.schema.json"
)

for payload in pipeline.run(
    source="palace.mp4",
    camera_id="CAM-001"
):
    print(payload)
```

Adjust configuration and file paths according to the repository structure.

The pipeline yields one validated tracking payload per frame without requiring notebook execution.

## 13. Output Files

| File | Description |
|---|---|
| `integrated_tracking_results.csv` | Integrated tracking records |
| `integrated_lifecycle_events.csv` | Integration-stage lifecycle events |
| `tracking_output.json` | Task 3.3 JSON output |
| `tracking_output.jsonl` | Task 3.3 per-frame JSON output |
| `final_tracking_output.json` | Complete final tracking output |
| `final_tracking_output.jsonl` | Final per-frame JSON output |
| `final_lifecycle_events.csv` | Final lifecycle events |
| `final_pipeline_summary.json` | Final execution and validation summary |

## 14. Current Limitations

- Evaluation was performed on a recorded video.
- Recorded-video timestamps are simulated replay timestamps, not original capture timestamps.
- Live-stream execution has not been validated.
- Actual backend HTTP ingestion has not been validated.
- Cross-camera global identity association is outside the scope of Task 3.
- Processing speed depends on hardware and runtime conditions.
- Schema validation and ID uniqueness checks do not replace tracking accuracy evaluation against ground truth.

## 15. Conclusion

All five single-camera tracking tasks have been implemented and locally tested.

The resulting pipeline provides reusable detection-tracking integration, lifecycle event monitoring, and validated per-frame JSON output for downstream HORUS components.
