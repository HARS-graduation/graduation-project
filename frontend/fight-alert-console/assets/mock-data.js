/* Mock data + adapter for the fight console.
   The mock follows the same shapes as the HTTP adapter, including the extended
   F3.1 fields (score alias, involved track_ids, tracks). It is deliberately the
   only place that invents data. */
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory(
      require("../data/scene.json"),
      require("./fight-model.js"),
      require("./fight-api.js")
    );
  } else {
    root.FightMock = factory(root.FIGHT_SCENE, root.FightModel, root.FightApi);
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function (scene, model, api) {
  "use strict";

  var CAMERAS = [
    {
      camera_id: "CAM-001",
      name: "Main Gate",
      zone: "Outdoor",
      status: "online",
      feed: false
    },
    {
      camera_id: "CAM-002",
      name: "Main Corridor",
      zone: "Building A",
      status: "online",
      feed: true
    },
    {
      camera_id: "CAM-003",
      name: "Lab Block",
      zone: "Building B",
      status: "degraded",
      feed: false
    },
    {
      camera_id: "CAM-004",
      name: "Parking",
      zone: "Outdoor",
      status: "online",
      feed: false
    }
  ];

  var SEED = [
    {
      event_id: "EVT-1007",
      event_type: "fight",
      camera_id: "CAM-002",
      camera_name: "Main Corridor",
      zone: "Building A",
      timestamp: "2026-12-08T10:16:30.000Z",
      confidence: 0.88,
      status: "new",
      track_ids: ["T-201", "T-202"],
      reason: "two persons, high motion for 2.1 s (live replay)",
      offset_s: 2.0
    },
    {
      event_id: "EVT-1001",
      event_type: "fight",
      camera_id: "CAM-002",
      camera_name: "Main Corridor",
      zone: "Building A",
      timestamp: "2026-12-08T10:15:02.000Z",
      confidence: 0.93,
      status: "new",
      track_ids: ["T-201", "T-202"],
      reason: "two persons, close contact, high motion for 2.4 s",
      offset_s: 2.0
    },
    {
      event_id: "EVT-1002",
      event_type: "fight",
      camera_id: "CAM-002",
      camera_name: "Main Corridor",
      zone: "Building A",
      timestamp: "2026-12-08T10:12:40.000Z",
      confidence: 0.71,
      status: "confirmed",
      track_ids: ["T-201", "T-202"],
      reason: "sustained motion after a short scuffle",
      offset_s: 2.0,
      status_by: "M. Ezzat",
      status_at: "2026-12-08T10:13:05.000Z"
    },
    {
      event_id: "EVT-1003",
      event_type: "fight",
      camera_id: "CAM-001",
      camera_name: "Main Gate",
      zone: "Outdoor",
      timestamp: "2026-12-08T10:09:12.000Z",
      confidence: 0.58,
      status: "dismissed",
      track_ids: ["T-201", "T-202"],
      reason: "two persons embraced - dismissed by operator",
      offset_s: 2.0,
      status_by: "M. Ezzat",
      status_at: "2026-12-08T10:09:40.000Z"
    },
    {
      event_id: "EVT-1004",
      event_type: "fight",
      camera_id: "CAM-003",
      camera_name: "Lab Block",
      zone: "Building B",
      timestamp: "2026-12-08T10:05:55.000Z",
      confidence: 0.44,
      status: "new",
      track_ids: ["T-203"],
      reason: "crowd surge, low confidence",
      offset_s: 2.0
    },
    {
      event_id: "EVT-1005",
      event_type: "fight",
      camera_id: "CAM-004",
      camera_name: "Parking",
      zone: "Outdoor",
      timestamp: "2026-12-08T09:58:20.000Z",
      confidence: 0.82,
      status: "confirmed",
      track_ids: ["T-201", "T-202"],
      reason: "repeated arm motion near a vehicle",
      offset_s: 2.0,
      status_by: "A. Hassan",
      status_at: "2026-12-08T09:59:02.000Z"
    },
    {
      event_id: "EVT-1006",
      event_type: "fight",
      camera_id: "CAM-002",
      camera_name: "Main Corridor",
      zone: "Building A",
      timestamp: "2026-12-08T09:55:00.000Z",
      confidence: 0.35,
      status: "new",
      track_ids: ["T-203"],
      reason: "fast arm motion, single person - possible false alarm",
      offset_s: 2.0
    }
  ];

  function clone(value) {
    return JSON.parse(JSON.stringify(value));
  }

  function frameAt(offsetSeconds) {
    var fps = scene.camera.fps;
    var index = Math.max(
      0,
      Math.min(scene.frames.length - 1, Math.round(offsetSeconds * fps))
    );
    return scene.frames[index];
  }

  function tracksFor(event) {
    var frame = frameAt(event.offset_s == null ? 2.0 : event.offset_s);
    var wanted = event.track_ids || [];
    var tracks = frame.tracks.filter(function (track) {
      return wanted.indexOf(track.track_id) !== -1;
    });
    return tracks.length ? tracks : frame.tracks;
  }

  function decorate(event) {
    var copy = clone(event);
    copy.tracks = tracksFor(copy);
    copy.clip_uri = copy.clip_uri || null;
    copy.snapshot_uri = copy.snapshot_uri || null;
    copy.received_at = copy.received_at || copy.timestamp;
    return copy;
  }

  function createMockApi(options) {
    options = options || {};
    var events = (options.events || SEED).map(decorate);
    var latency = options.latency == null ? 140 : options.latency;
    var fail = options.fail || "";
    var actor = options.actor || "M. Ezzat";
    var listeners = [];
    var liveTimer = null;
    var stopped = false;
    var liveSeq = 0;

    function sleep(ms) {
      return new Promise(function (resolve) {
        setTimeout(resolve, ms);
      });
    }

    function failure() {
      if (fail === "offline") {
        return new api.ApiError(
          "network",
          "Cannot reach the alerts API. Check that the backend is running.",
          { retryable: true }
        );
      }
      if (fail === "timeout") {
        return new api.ApiError(
          "timeout",
          "The alerts API did not reply within 4000 ms.",
          { retryable: true }
        );
      }
      if (fail === "api") {
        return new api.ApiError("http", "The alerts API returned 500.", {
          status: 500,
          code: "internal_error",
          retryable: true
        });
      }
      return null;
    }

    function listAlerts(listOptions) {
      listOptions = listOptions || {};
      var started = Date.now();
      return sleep(latency).then(function () {
        var problem = failure();
        if (problem) throw problem;
        if (fail === "malformed") {
          throw new model.ContractError(
            "bad_page",
            "Alert list must be an array or an object with an items array.",
            "items"
          );
        }
        var filtered = events.slice();
        if (listOptions.cameraId && listOptions.cameraId !== "all") {
          filtered = filtered.filter(function (event) {
            return event.camera_id === listOptions.cameraId;
          });
        }
        if (listOptions.status && listOptions.status !== "all") {
          filtered = filtered.filter(function (event) {
            return event.status === listOptions.status;
          });
        }
        if (listOptions.sensitivity != null) {
          var threshold = model.thresholdFor(listOptions.sensitivity);
          filtered = filtered.filter(function (event) {
            return event.confidence >= threshold;
          });
        }
        model.sortNewestFirst(filtered);
        var limit = listOptions.limit || 100;
        return {
          items: clone(filtered.slice(0, limit)),
          total: filtered.length,
          limit: limit,
          offset: 0,
          skipped: 0,
          latencyMs: Date.now() - started
        };
      });
    }

    function getAlert(eventId) {
      return sleep(Math.min(latency, 80)).then(function () {
        var problem = failure();
        if (problem) throw problem;
        var found = events.filter(function (event) {
          return event.event_id === eventId;
        })[0];
        if (!found) {
          throw new api.ApiError("http", "No alert with event_id " + eventId + ".", {
            status: 404,
            code: "alert_not_found"
          });
        }
        return clone(found);
      });
    }

    function decide(eventId, status) {
      return sleep(Math.min(latency, 120)).then(function () {
        var problem = failure();
        if (problem) throw problem;
        var found = events.filter(function (event) {
          return event.event_id === eventId;
        })[0];
        if (!found) {
          throw new api.ApiError("http", "No alert with event_id " + eventId + ".", {
            status: 404,
            code: "alert_not_found"
          });
        }
        if (found.status !== "new") {
          throw new api.ApiError(
            "http",
            "Alert is already '" + found.status + "'; only 'new' alerts can be decided.",
            {
              status: 409,
              code: "invalid_status_transition",
              details: { current: found.status, requested: status }
            }
          );
        }
        found.status = status;
        found.status_by = actor;
        found.status_at = new Date().toISOString();
        return clone(found);
      });
    }

    function buildLiveEvent() {
      liveSeq += 1;
      var latest = 0;
      events.forEach(function (item) {
        latest = Math.max(latest, new Date(item.timestamp).getTime());
      });
      var now = new Date(Math.max(Date.now(), latest + 60000));
      var event = {
        event_id: "EVT-LIVE-" + String(liveSeq).padStart(2, "0"),
        event_type: "fight",
        camera_id: "CAM-002",
        camera_name: "Main Corridor",
        zone: "Building A",
        timestamp: now.toISOString(),
        confidence: 0.9,
        status: "new",
        track_ids: ["T-201", "T-202"],
        reason: "live push: two persons, high motion",
        offset_s: 2.0
      };
      var decorated = decorate(event);
      events.unshift(decorated);
      return decorated;
    }

    function connectLive(handlers) {
      handlers = handlers || {};
      stopped = false;
      if (handlers.onStatus) {
        handlers.onStatus({
          channel: "mock_live",
          detail: "mock_stream",
          wsUrl: null,
          pollMs: 0,
          lastSuccessAt: new Date().toISOString()
        });
      }
      if (options.autoLive) {
        liveTimer = setInterval(function () {
          if (stopped) return;
          var event = buildLiveEvent();
          if (handlers.onEvent) handlers.onEvent(event);
        }, options.autoLiveMs || 12000);
      }
      return {
        stop: function () {
          stopped = true;
          if (liveTimer) clearInterval(liveTimer);
          liveTimer = null;
        },
        trigger: function () {
          var event = buildLiveEvent();
          if (handlers.onEvent) handlers.onEvent(event);
          return event;
        },
        pollNow: function () {
          return listAlerts({ limit: 100 }).then(function (page) {
            if (handlers.onPage) handlers.onPage(page);
            return page;
          });
        },
        getMode: function () {
          return "mock_live";
        }
      };
    }

    return {
      mode: "mock",
      cameras: CAMERAS,
      scene: scene,
      listAlerts: listAlerts,
      getAlert: getAlert,
      decide: decide,
      connectLive: connectLive,
      events: function () {
        return clone(events);
      }
    };
  }

  return {
    CAMERAS: CAMERAS,
    SEED: SEED,
    createMockApi: createMockApi,
    tracksFor: tracksFor
  };
});
