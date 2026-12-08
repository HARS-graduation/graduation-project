"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const M = require("../../../frontend/fight-alert-console/assets/fight-model.js");

function raw(overrides) {
  return Object.assign(
    {
      event_id: "EVT-1",
      event_type: "fight",
      camera_id: "CAM-002",
      camera_name: "Main Corridor",
      zone: "Building A",
      timestamp: "2026-12-08T10:15:02.000Z",
      confidence: 0.93,
      status: "new",
      track_ids: ["T-201", "T-202"],
      reason: "two persons"
    },
    overrides || {}
  );
}

test("normaliseAlert maps score and involved track ids", () => {
  const alert = M.normaliseAlert(
    raw({
      confidence: undefined,
      score: 0.81,
      track_ids: undefined,
      involved_track_ids: ["T-1", "T-1", "T-2"],
      tracks: [{ track_id: "T-3", bbox: [1, 2, 30, 40], confidence: 0.9 }]
    })
  );
  assert.equal(alert.event_id, "EVT-1");
  assert.equal(alert.event_type, "fight");
  assert.equal(alert.confidence, 0.81);
  assert.deepEqual(alert.track_ids, ["T-1", "T-2", "T-3"]);
  assert.equal(alert.tracks.length, 1);
  assert.equal(alert.status, "new");
});

test("normaliseAlert accepts a single track_id from the current backend", () => {
  const alert = M.normaliseAlert(raw({ track_ids: undefined, track_id: "trk-12" }));
  assert.deepEqual(alert.track_ids, ["trk-12"]);
});

test("normaliseAlert rejects non-fight events, bad scores and bad status", () => {
  assert.throws(() => M.normaliseAlert(raw({ event_type: "smoking" })), /event_type=fight/);
  assert.throws(() => M.normaliseAlert(raw({ confidence: 1.7 })), /between 0 and 1/);
  assert.throws(() => M.normaliseAlert(raw({ timestamp: "not-a-date" })), /ISO-8601/);
  assert.throws(() => M.normaliseAlert(raw({ status: "closed" })), /new, confirmed or dismissed/);
  assert.throws(() => M.normaliseAlert(raw({ event_id: " " })), /event_id/);
});

test("normalisePage skips non-fight rows and sorts newest first", () => {
  const page = M.normalisePage({
    items: [
      raw({ event_id: "OLD", timestamp: "2026-12-08T10:00:00.000Z" }),
      raw({ event_id: "SMOKE", event_type: "smoking" }),
      raw({ event_id: "NEW", timestamp: "2026-12-08T10:20:00.000Z" })
    ],
    total: 3
  });
  assert.deepEqual(page.items.map((a) => a.event_id), ["NEW", "OLD"]);
  assert.equal(page.skipped, 1);
});

test("sensitivity maps to a confidence threshold", () => {
  assert.equal(M.thresholdFor(0), 0.9);
  assert.equal(M.thresholdFor(50), 0.65);
  assert.equal(M.thresholdFor(100), 0.4);
  assert.equal(M.thresholdFor(-20), 0.9);
  assert.equal(M.thresholdFor(500), 0.4);
  assert.equal(M.sensitivityLabel(10), "Low");
  assert.equal(M.sensitivityLabel(50), "Standard");
  assert.equal(M.sensitivityLabel(80), "High");
});

test("filterAlerts applies threshold, camera, status and query", () => {
  const alerts = [
    M.normaliseAlert(raw({ event_id: "A", confidence: 0.65 })),
    M.normaliseAlert(raw({ event_id: "B", confidence: 0.64 })),
    M.normaliseAlert(raw({ event_id: "C", confidence: 0.9, camera_id: "CAM-001", camera_name: "Main Gate" })),
    M.normaliseAlert(raw({ event_id: "D", confidence: 0.8, status: "confirmed" }))
  ];
  assert.deepEqual(
    M.filterAlerts(alerts, { sensitivity: 50 }).map((a) => a.event_id),
    ["A", "C", "D"]
  );
  assert.deepEqual(
    M.filterAlerts(alerts, { sensitivity: 50, cameraId: "CAM-001" }).map((a) => a.event_id),
    ["C"]
  );
  assert.deepEqual(
    M.filterAlerts(alerts, { sensitivity: 50, status: "confirmed" }).map((a) => a.event_id),
    ["D"]
  );
  assert.deepEqual(
    M.filterAlerts(alerts, { sensitivity: 50, query: "main corridor" }).map((a) => a.event_id),
    ["A", "D"]
  );
  assert.equal(M.countBelowThreshold(alerts, { sensitivity: 50 }), 1);
});

test("mergeAlerts dedupes and never regresses an operator decision", () => {
  const confirmed = M.normaliseAlert(raw({ event_id: "A", status: "confirmed" }));
  const stale = M.normaliseAlert(raw({ event_id: "A", status: "new" }));
  const fresh = M.normaliseAlert(raw({ event_id: "B", timestamp: "2026-12-08T10:16:00.000Z" }));
  const result = M.mergeAlerts([confirmed], [stale, fresh]);
  assert.equal(result.items.length, 2);
  assert.equal(result.items.find((a) => a.event_id === "A").status, "confirmed");
  assert.equal(result.added, 1);
  assert.equal(result.updated, 1);
});

test("decideAlert only accepts new alerts", () => {
  const alert = M.normaliseAlert(raw());
  const decided = M.decideAlert(alert, "confirmed", "M. Ezzat", "2026-12-08T10:16:00.000Z");
  assert.equal(decided.status, "confirmed");
  assert.equal(decided.status_by, "M. Ezzat");
  assert.throws(() => M.decideAlert(decided, "dismissed"), /already confirmed/);
  assert.throws(() => M.decideAlert(alert, "new"), /confirmed or dismissed/);
});

test("timelineGroups groups by UTC minute with new counts", () => {
  const alerts = [
    M.normaliseAlert(raw({ event_id: "A", timestamp: "2026-12-08T10:15:02.000Z" })),
    M.normaliseAlert(raw({ event_id: "B", timestamp: "2026-12-08T10:15:40.000Z", status: "confirmed" })),
    M.normaliseAlert(raw({ event_id: "C", timestamp: "2026-12-08T10:12:40.000Z" }))
  ];
  const groups = M.timelineGroups(alerts, 1);
  assert.equal(groups.length, 2);
  assert.equal(groups[0].label, "10:15");
  assert.equal(groups[0].count, 2);
  assert.equal(groups[0].newCount, 1);
  assert.equal(groups[0].peak, 0.93);
  assert.equal(groups[1].label, "10:12");
});

test("eventOffsetSeconds clamps to zero and rounds to a tenth", () => {
  assert.equal(
    M.eventOffsetSeconds("2026-12-08T10:15:02.000Z", "2026-12-08T10:15:00.000Z"),
    2
  );
  assert.equal(
    M.eventOffsetSeconds("2026-12-08T10:14:00.000Z", "2026-12-08T10:15:00.000Z"),
    0
  );
});

test("format helpers keep a stable display", () => {
  assert.equal(M.formatScore(0.934), "93%");
  assert.equal(M.formatTime("2026-12-08T10:15:02.000Z"), "10:15:02");
  assert.equal(M.formatAge("2026-12-08T10:15:00.000Z", Date.parse("2026-12-08T10:15:05.000Z")), "5 s ago");
});
