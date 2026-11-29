# Task 3.1 & 3.2 — Single-Camera Tracking and Lifecycle Management

**Owner:** Rana  
**Depends on:** Task 1.3 (Mahmoud)  
**Feeds:** Tasks 3.3, 3.4, and 3.5  
**Status:** Implemented and tested

## 1. Summary

This module implements single-camera person tracking using the baseline tracker selected in Task 1.3.

The implementation covers:

- Tracker setup and initialization.
- Detection-to-track association using BoT-SORT.
- Track ID extraction and validation.
- Track lifecycle monitoring.
- Tracking visualization.
- MOT and CSV output generation.
- Lifecycle unit testing.

## 2. Tracker Configuration

The configuration selected by Mahmoud in Task 1.3 was used without modification.

| Parameter | Value |
|---|---|
| Detection Model | YOLO11m |
| Tracker | BoT-SORT |
| ReID | Disabled |
| Confidence | 0.25 |
| Track Buffer | 90 |
| Match Threshold | 0.8 |
| GMC Method | sparseOptFlow |
| Object Class | Person (0) |
| Configuration | botsort_noreid_90.yaml |

YOLO11m is used as the current detector until the person detection module is ready for integration.

## 3. Task 3.1 — Tracker Setup

The tracker was successfully initialized and tested on the palace video.

The implementation extracts bounding boxes, tracking IDs, and confidence scores for each processed frame.

A minimum bounding box height of 80 pixels was used for the initial MOT output, following the baseline evaluation procedure.

### Results

| Metric | Value |
|---|---:|
| Processed Frames | 326 |
| Tracking Records | 3241 |
| Unique Track IDs | 36 |
| Duplicate IDs Within Frames | 0 |
| Processing Time | 17.09 seconds |
| Processing FPS | 19.08 |
| GPU | Tesla T4 |

The tracking results were exported in MOT format, and a visualization video was generated.

## 4. Task 3.2 — Association and Lifecycle Management

BoT-SORT handles detection-to-track association internally.

An additional lifecycle monitoring class, `TrackLifecycleManager`, was implemented to manage and record the observed tracking states.

The final lifecycle analysis uses tracking outputs without the 80-pixel bounding box height filter.

### Lifecycle States

- NEW: A track ID appears for the first time.
- ACTIVE: An existing track continues to appear.
- LOST: A previously observed track is temporarily missing.
- RECOVERED: A lost track appears again with the same ID.
- REMOVED: A track remains missing beyond the configured track buffer.

### Final Results

| Metric | Value |
|---|---:|
| Tracking Records | 3293 |
| Unique Track IDs | 38 |
| Duplicate IDs Within Frames | 0 |
| Invalid Track IDs | 0 |
| Total Lifecycle Events | 299 |

### Lifecycle Events

| Event | Count |
|---|---:|
| NEW | 38 |
| ACTIVE | 96 |
| LOST | 89 |
| RECOVERED | 59 |
| REMOVED | 17 |

These values represent tracking IDs and lifecycle events, not the number of unique physical people.

## 5. Testing

Four unit tests were implemented and successfully passed.

| Test | Result |
|---|---|
| NEW to ACTIVE | Passed |
| LOST to RECOVERED | Passed |
| LOST to REMOVED | Passed |
| Multiple Track IDs | Passed |

These tests validate the lifecycle monitoring logic. They do not establish the absence of identity switches or validate the internal association accuracy of BoT-SORT.

## 6. Files

| File | Description |
|---|---|
| Task_3_1_3_2_Single_Camera_Tracking.ipynb | Implementation and testing notebook |
| botsort_noreid_90.yaml | Selected tracker configuration |
| pred_rana_botsort_noreid_90.txt | Filtered tracking results in MOT format |
| tracking_association.csv | Final unfiltered tracking output |
| track_lifecycle_events.csv | Recorded lifecycle transitions |
| track_summary.csv | Summary and statistics for each track |
| tracking_preview.mp4 | Tracking visualization |
| README.md | Documentation and integration notes |

## 7. How to Run

1. Open the notebook in Google Colab.
2. Enable a T4 GPU runtime.
3. Run the installation and import cells.
4. Upload `palace.mp4`, `botsort_noreid_90.yaml`, `pred_botsort_noreid_90.txt` from Task 1.3, and `task1.2_package.zip` from Task 1.2.
5. Run the remaining cells sequentially.
6. The model weights will be downloaded automatically.
7. The tracking and lifecycle output files will be generated.

## 8. For Rahaf — Person Detector Integration (Task 3.4)

The tracking module currently uses YOLO11m as the temporary person detector.

Once the person detection module is ready, the detector will be integrated with the selected BoT-SORT tracker.

### Required from the detection module

- Final detector model or model weights.
- Inference code or callable interface.
- Person class ID.
- Bounding box coordinate format.
- Detection confidence scores.
- Recommended confidence threshold.
- Required preprocessing steps.
- Required dependencies.

The current tracker expects person detections associated with individual video frames.

The existing tracking configuration and lifecycle monitoring logic will be reused where compatible.

## 9. For Mohamed Gehad — Tracking JSON Output (Task 3.3)

The main file for JSON integration is `tracking_association.csv`.

### Available Tracking Fields

| Field | Description | Type |
|---|---|---|
| frame | Frame number, starting from 1 | Integer |
| track_id | Local tracking identifier | Integer |
| x | Bounding box left coordinate | Float |
| y | Bounding box top coordinate | Float |
| width | Bounding box width | Float |
| height | Bounding box height | Float |
| confidence | Detection confidence score | Float |

Bounding boxes are represented in pixel coordinates using the XYWH format, where X and Y refer to the top-left corner.

Lifecycle events are available in `track_lifecycle_events.csv` with the following fields:

- frame
- track_id
- state

Track IDs are local to the tracking session and should not be treated as global person identifiers.

### Required from Task 4.1

- Final JSON schema.
- Required fields and data types.
- Expected bounding box format.
- Camera ID format.
- Timestamp format.
- Whether lifecycle states and events should be included.
- Expected output structure per frame or per track.

Task 3.3 will be implemented after the final JSON schema is provided.

## 10. Limitations

- The test video is a compressed version of the original baseline video: 848 × 464 pixels and 326 frames instead of 1280 × 720 pixels and 329 frames.
- Direct numerical comparison with Mahmoud's baseline is therefore not conclusive.
- The lifecycle manager monitors observable tracking outputs rather than the internal BoT-SORT states.
- The tracker is currently tested using a single short video.
- Cross-camera tracking and global identity management are outside the current implementation.
- Final detector and JSON integration are pending.

## 11. Next Steps

- Task 3.3: Generate tracking JSON according to the approved schema from Task 4.1.
- Task 3.4: Integrate the final person detector.
- Task 3.5: Assemble and validate the complete tracking pipeline.
