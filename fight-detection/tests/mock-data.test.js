"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const M = require("../../../frontend/fight-alert-console/assets/fight-model.js");
const MOCK = require("../../../frontend/fight-alert-console/assets/mock-data.js");

test("mock seed follows the fight contract and has seven events", () => {
  const page = M.normalisePage({ items: MOCK.SEED });
  assert.equal(page.items.length, 7);
  assert.ok(page.items.every((alert) => alert.event_type === "fight"));
  assert.ok(page.items.every((alert) => alert.track_ids.length > 0));
  assert.equal(page.items[0].event_id, "EVT-1007");
  assert.equal(MOCK.CAMERAS.length, 4);
});

test("mock list filters by camera, status and sensitivity", async () => {
  const api = MOCK.createMockApi({ latency: 0 });
  const all = await api.listAlerts({ limit: 100 });
  assert.equal(all.total, 7);
  const camera = await api.listAlerts({ cameraId: "CAM-002", limit: 100 });
  assert.ok(camera.items.every((event) => event.camera_id === "CAM-002"));
  const confirmed = await api.listAlerts({ status: "confirmed", limit: 100 });
  assert.ok(confirmed.items.every((event) => event.status === "confirmed"));
  const high = await api.listAlerts({ sensitivity: 0, limit: 100 });
  assert.ok(high.items.every((event) => event.confidence >= 0.9));
  assert.equal(high.items.length, 1);
});

test("mock decisions are one-way and a second decision is a 409", async () => {
  const api = MOCK.createMockApi({ latency: 0 });
  const updated = await api.decide("EVT-1001", "confirmed");
  assert.equal(updated.status, "confirmed");
  assert.equal(updated.status_by, "M. Ezzat");
  await assert.rejects(
    () => api.decide("EVT-1001", "dismissed"),
    (error) => error.status === 409 && error.code === "invalid_status_transition"
  );
});

test("mock live trigger emits a contract-shaped event with tracks", () => {
  const api = MOCK.createMockApi({ latency: 0 });
  const events = [];
  const live = api.connectLive({ onEvent: (event) => events.push(event) });
  const event = live.trigger();
  assert.equal(events.length, 1);
  assert.ok(event.event_id.startsWith("EVT-LIVE-"));
  assert.equal(event.track_ids.length, 2);
  assert.equal(event.tracks.length, 2);
  assert.ok(event.tracks.every((track) => track.bbox.length === 4));
  live.stop();
});

test("mock failure modes surface as API errors", async () => {
  const offline = MOCK.createMockApi({ latency: 0, fail: "offline" });
  await assert.rejects(
    () => offline.listAlerts(),
    (error) => error.kind === "network" && error.retryable
  );
  const broken = MOCK.createMockApi({ latency: 0, fail: "api" });
  await assert.rejects(
    () => broken.listAlerts(),
    (error) => error.status === 500
  );
  const malformed = MOCK.createMockApi({ latency: 0, fail: "malformed" });
  await assert.rejects(
    () => malformed.listAlerts(),
    (error) => error.name === "ContractError"
  );
});
