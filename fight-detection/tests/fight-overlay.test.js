"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const O = require("../../../frontend/fight-alert-console/assets/fight-overlay.js");

test("fit letterboxes a 16:9 frame inside a taller player", () => {
  const fit = O.fit(960, 540, 960, 700);
  assert.equal(fit.scale, 1);
  assert.equal(fit.x, 0);
  assert.equal(fit.y, 80);
  assert.equal(fit.w, 960);
  assert.equal(fit.h, 540);
});

test("fit scales down when the player is narrower", () => {
  const fit = O.fit(960, 540, 480, 270);
  assert.equal(fit.scale, 0.5);
  assert.equal(fit.w, 480);
  assert.equal(fit.h, 270);
});

test("plan marks involved tracks, keeps others and counts invalid boxes", () => {
  const plan = O.plan({
    tracks: [
      { track_id: "T-201", bbox: [100, 100, 200, 400], confidence: 0.94 },
      { track_id: "T-202", bbox: [300, 120, 420, 420], confidence: 0.91 },
      { track_id: "T-203", bbox: [600, 200, 680, 400], confidence: 0.9 },
      { track_id: "BAD", bbox: [10, 10, 5, 5] },
      { track_id: "NO-BOX" }
    ],
    involvedIds: ["T-201", "T-202"],
    frameW: 960,
    frameH: 540,
    cssW: 960,
    cssH: 540
  });
  assert.equal(plan.boxes.length, 3);
  assert.equal(plan.invalidCount, 2);
  assert.equal(plan.involvedCount, 2);
  assert.equal(plan.link !== null, true);
  assert.deepEqual(
    plan.boxes.filter((b) => b.kind === "involved").map((b) => b.track_id).sort(),
    ["T-201", "T-202"]
  );
  assert.equal(plan.boxes.find((b) => b.track_id === "T-203").kind, "other");
  assert.match(plan.boxes.find((b) => b.track_id === "T-201").label, /^INVOLVED/);
});

test("plan uses the letterbox offset for every box", () => {
  const plan = O.plan({
    tracks: [{ track_id: "T-1", bbox: [0, 0, 96, 54], confidence: 0.8 }],
    involvedIds: [],
    frameW: 960,
    frameH: 540,
    cssW: 960,
    cssH: 700
  });
  const box = plan.boxes[0];
  assert.equal(box.rect.x, 0);
  assert.equal(box.rect.y, 80);
  assert.equal(box.rect.w, 96);
  assert.equal(box.rect.h, 54);
});

test("hitTest returns the topmost box under the pointer", () => {
  const plan = O.plan({
    tracks: [
      { track_id: "T-1", bbox: [0, 0, 100, 100] },
      { track_id: "T-2", bbox: [50, 50, 150, 150] }
    ],
    involvedIds: ["T-2"],
    frameW: 960,
    frameH: 540,
    cssW: 960,
    cssH: 540
  });
  assert.equal(O.hitTest(plan, 60, 60).track_id, "T-2");
  assert.equal(O.hitTest(plan, 10, 10).track_id, "T-1");
  assert.equal(O.hitTest(plan, 900, 500), null);
});

test("rectFromBbox rejects inverted or missing coordinates", () => {
  const fit = O.fit(960, 540, 960, 540);
  assert.equal(O.rectFromBbox([10, 10, 5, 50], fit), null);
  assert.equal(O.rectFromBbox([0, 0, 10], fit), null);
  assert.deepEqual(O.rectFromBbox([10, 20, 30, 50], fit), {
    x: 10,
    y: 20,
    w: 20,
    h: 30
  });
});
