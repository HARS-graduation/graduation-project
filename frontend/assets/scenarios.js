/* Tracking scenarios derived from the generated baseline.
   The baseline is the "good" model output; the other scenarios inject the
   failure modes that the QA run has to detect. */

(function (global) {
  "use strict";

  var base = global.TRACKING_BASE;
  if (!base) {
    throw new Error("TRACKING_BASE is missing - load data/baseline.js first");
  }

  var META = {
    baseline: {
      label: "Baseline",
      note: "3 tracks, one pillar occlusion, two exits. This is the reference output."
    },
    "id-switch": {
      label: "ID switch",
      note: "T-101 and T-102 exchange identities while they cross at 6 s, then swap back at 7 s."
    },
    "lost-stale": {
      label: "Stale tracks",
      note: "T-102 and T-103 keep reporting after they leave the frame (ghost boxes)."
    },
    "occlusion-fragment": {
      label: "Occlusion fragment",
      note: "T-101 is dropped behind the pillar and comes back as a new ID, T-104."
    },
    crowded: {
      label: "Crowded view",
      note: "21 extra low-confidence tracks for list and overlay load testing."
    },
    empty: {
      label: "No detections",
      note: "Frames arrive, the detector returns nothing."
    }
  };

  function clone(value) {
    return JSON.parse(JSON.stringify(value));
  }

  function find(frame, id) {
    for (var i = 0; i < frame.objects.length; i++) {
      if (frame.objects[i].id === id) return frame.objects[i];
    }
    return null;
  }

  function lastBox(id) {
    for (var i = base.frames.length - 1; i >= 0; i--) {
      var object = find(base.frames[i], id);
      if (object) return object;
    }
    return null;
  }

  function idSwitch(frames) {
    for (var i = 60; i <= 70; i++) {
      var a = find(frames[i], "T-101");
      var b = find(frames[i], "T-102");
      if (a && b) {
        a.id = "T-102"; a.gid = "GID-2202";
        b.id = "T-101"; b.gid = "GID-2201";
      }
    }
  }

  function stale(frames) {
    var ghostA = lastBox("T-103");
    var ghostB = lastBox("T-102");
    for (var i = 100; i < frames.length; i++) {
      if (ghostA) {
        frames[i].objects.push({ id: "T-103", gid: "GID-2203", cls: "person",
          box: ghostA.box.slice(), conf: 0.69, state: "active", ghost: true });
      }
    }
    for (var j = 115; j < frames.length; j++) {
      if (ghostB) {
        frames[j].objects.push({ id: "T-102", gid: "GID-2202", cls: "person",
          box: ghostB.box.slice(), conf: 0.65, state: "active", ghost: true });
      }
    }
  }

  function fragment(frames) {
    var last = null;
    for (var i = 0; i < frames.length; i++) {
      var object = find(frames[i], "T-101");
      if (i >= 60 && i <= 69) {
        if (object) {
          last = object.box.slice();
          frames[i].objects = frames[i].objects.filter(function (o) { return o.id !== "T-101"; });
        }
      } else if (i >= 70 && object) {
        object.id = "T-104";
        object.gid = "GID-2299";
      }
    }
    return last;
  }

  function crowded(frames) {
    var colors = ["#a78bfa", "#f472b6", "#fbbf24", "#34d399", "#60a5fa"];
    var extras = [];
    for (var k = 0; k < 21; k++) {
      extras.push({
        id: "T-" + (201 + k),
        gid: "GID-" + (3000 + k),
        cls: k % 9 === 0 ? "vehicle" : "person",
        color: colors[k % colors.length],
        first: 0,
        last: 119,
        note: "synthetic track for the crowded scenario"
      });
    }
    for (var i = 0; i < frames.length; i++) {
      for (var j = 0; j < extras.length; j++) {
        var t = extras[j];
        if ((i + j * 3) % 11 === 0) continue;      /* simulated missed detections */
        var x = 60 + ((j * 137 + i * (2 + (j % 3))) % 840);
        var y = 300 + ((j * 53) % 150);
        var w = 26 + (j % 4) * 4;
        var h = 74 + (j % 5) * 7;
        frames[i].objects.push({
          id: t.id, gid: t.gid, cls: t.cls,
          box: [x, y, w, h],
          conf: Math.round((0.31 + ((j * 17) % 57) / 100) * 100) / 100,
          state: "active",
          synthetic: true
        });
      }
    }
    return extras;
  }

  function build(name) {
    var key = META[name] ? name : "baseline";
    var frames = clone(base.frames);
    var tracks = clone(base.tracks);
    var events = clone(base.events);
    var notes = [];

    if (key === "id-switch") {
      idSwitch(frames);
      events.push({ frame: 60, type: "suspected_id_switch", track: "T-101",
        text: "Identity change on T-101 / T-102 during the crossing" });
    }

    if (key === "lost-stale") {
      stale(frames);
      events.push({ frame: 100, type: "stale_track", track: "T-103",
        text: "T-103 still reported after leaving the frame" });
    }

    if (key === "occlusion-fragment") {
      fragment(frames);
      tracks.push({ id: "T-104", gid: "GID-2299", cls: "person", first: 70, last: 119,
        color: "#a78bfa", note: "new ID created after the occlusion" });
      events.push({ frame: 70, type: "new_id", track: "T-104",
        text: "T-101 returned as T-104 after the pillar" });
    }

    if (key === "crowded") {
      var extras = crowded(frames);
      tracks = tracks.concat(extras);
      notes.push("21 synthetic tracks added; 1 in 11 detections removed on purpose.");
    }

    if (key === "empty") {
      frames = frames.map(function (f) { return { t: f.t, objects: [] }; });
      tracks = [];
      events = [];
    }

    return {
      name: key,
      label: META[key].label,
      note: META[key].note,
      notes: notes,
      camera: clone(base.camera),
      meta: clone(base.meta),
      startedAt: "2026-12-02T09:14:22Z",
      tracks: tracks,
      frames: frames,
      gt: clone(base.gt),
      events: events
    };
  }

  global.TrackingScenarios = {
    meta: META,
    names: Object.keys(META),
    build: build,
    baseline: base
  };
})(window);
