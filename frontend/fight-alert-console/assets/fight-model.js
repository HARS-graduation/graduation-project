/* Pure fight-alert logic: normalisation, sensitivity, merge, decisions, timeline.
   No DOM and no network, so the same functions run in the browser and in the
   Node test suite (qa/fight-detection/tests). */
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.FightModel = factory();
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  var STATUSES = ["new", "confirmed", "dismissed"];
  var MAX_ALERTS = 500;

  function ContractError(code, message, field) {
    this.name = "ContractError";
    this.code = code;
    this.message = message;
    this.field = field || null;
  }
  ContractError.prototype = Object.create(Error.prototype);
  ContractError.prototype.constructor = ContractError;

  function isFiniteNumber(value) {
    return typeof value === "number" && isFinite(value);
  }

  function uniqueStrings(values) {
    var seen = Object.create(null);
    var out = [];
    (values || []).forEach(function (value) {
      var text = value == null ? "" : String(value).trim();
      if (!text || seen[text]) return;
      seen[text] = true;
      out.push(text);
    });
    return out;
  }

  function normaliseIdList(raw) {
    var ids = [];
    var candidates = [
      raw.track_ids,
      raw.involved_track_ids,
      raw.involved_ids
    ];
    candidates.forEach(function (list) {
      if (Array.isArray(list)) ids = ids.concat(list);
    });
    if (Array.isArray(raw.tracks)) {
      raw.tracks.forEach(function (track) {
        if (track && track.track_id != null) ids.push(track.track_id);
      });
    }
    if (raw.track_id != null) ids.push(raw.track_id);
    return uniqueStrings(ids);
  }

  function normaliseTrack(track) {
    if (!track || typeof track !== "object") return null;
    var id = track.track_id;
    if (id == null || String(id).trim() === "") return null;
    var bbox = track.bbox;
    if (!Array.isArray(bbox) || bbox.length !== 4) return null;
    var numbers = bbox.map(Number);
    if (!numbers.every(isFiniteNumber)) return null;
    var x1 = numbers[0];
    var y1 = numbers[1];
    var x2 = numbers[2];
    var y2 = numbers[3];
    if (x2 <= x1 || y2 <= y1) return null;
    return {
      track_id: String(id).trim(),
      global_id: track.global_id == null ? null : String(track.global_id),
      bbox: numbers,
      confidence: typeof track.confidence === "number" ? track.confidence : null,
      class_name: track.class_name || "person"
    };
  }

  function normaliseAlert(raw) {
    if (!raw || typeof raw !== "object") {
      throw new ContractError("not_object", "Alert payload must be an object.");
    }
    if (raw.alert && typeof raw.alert === "object") raw = raw.alert;

    var eventId = raw.event_id;
    if (eventId == null || String(eventId).trim() === "") {
      throw new ContractError("missing_event_id", "Alert has no event_id.", "event_id");
    }

    var type = raw.event_type || "fight";
    if (String(type) !== "fight") {
      throw new ContractError(
        "not_fight",
        "This console only accepts event_type=fight (received " + type + ").",
        "event_type"
      );
    }

    var cameraId = raw.camera_id;
    if (cameraId == null || String(cameraId).trim() === "") {
      throw new ContractError(
        "missing_camera_id",
        "Alert has no camera_id.",
        "camera_id"
      );
    }

    var timestamp = raw.timestamp;
    var parsed = timestamp instanceof Date ? timestamp : new Date(timestamp);
    if (isNaN(parsed.getTime())) {
      throw new ContractError(
        "bad_timestamp",
        "Alert timestamp is not a valid ISO-8601 instant.",
        "timestamp"
      );
    }

    var score = raw.confidence;
    if (score == null && raw.score != null) score = raw.score;
    if (!isFiniteNumber(score) || score < 0 || score > 1) {
      throw new ContractError(
        "bad_confidence",
        "Alert confidence/score must be a number between 0 and 1.",
        "confidence"
      );
    }

    var status = raw.status == null ? "new" : String(raw.status);
    if (STATUSES.indexOf(status) === -1) {
      throw new ContractError(
        "bad_status",
        "Alert status must be new, confirmed or dismissed.",
        "status"
      );
    }

    var trackIds = normaliseIdList(raw);
    var tracks = Array.isArray(raw.tracks)
      ? raw.tracks.map(normaliseTrack).filter(Boolean)
      : [];

    return {
      event_id: String(eventId).trim(),
      event_type: "fight",
      camera_id: String(cameraId).trim(),
      camera_name: raw.camera_name || String(cameraId).trim(),
      zone: raw.zone || "",
      timestamp: parsed.toISOString(),
      confidence: Math.round(score * 10000) / 10000,
      status: status,
      track_ids: trackIds,
      tracks: tracks,
      reason: raw.reason || "",
      clip_uri: raw.clip_uri || null,
      snapshot_uri: raw.snapshot_uri || null,
      status_by: raw.status_by || null,
      status_at: raw.status_at || null,
      received_at: raw.received_at || null
    };
  }

  function normalisePage(payload) {
    var source = payload;
    if (payload && !Array.isArray(payload) && Array.isArray(payload.items)) {
      source = payload.items;
    }
    if (!Array.isArray(source)) {
      throw new ContractError(
        "bad_page",
        "Alert list must be an array or an object with an items array.",
        "items"
      );
    }
    var items = [];
    var skipped = 0;
    source.forEach(function (raw) {
      try {
        items.push(normaliseAlert(raw));
      } catch (error) {
        if (error && error.code === "not_fight") {
          skipped += 1;
          return;
        }
        throw error;
      }
    });
    sortNewestFirst(items);
    return {
      items: items,
      total: payload && isFiniteNumber(payload.total) ? payload.total : items.length,
      limit: payload && isFiniteNumber(payload.limit) ? payload.limit : items.length,
      offset: payload && isFiniteNumber(payload.offset) ? payload.offset : 0,
      skipped: skipped
    };
  }

  function sortNewestFirst(items) {
    items.sort(function (a, b) {
      var delta = new Date(b.timestamp) - new Date(a.timestamp);
      if (delta !== 0) return delta;
      return String(b.event_id).localeCompare(String(a.event_id));
    });
    return items;
  }

  function thresholdFor(sensitivity) {
    var value = Number(sensitivity);
    if (!isFiniteNumber(value)) value = 50;
    value = Math.max(0, Math.min(100, value));
    return Math.round((0.9 - 0.005 * value) * 100) / 100;
  }

  function sensitivityLabel(sensitivity) {
    var value = Math.max(0, Math.min(100, Number(sensitivity) || 0));
    if (value < 25) return "Low";
    if (value < 60) return "Standard";
    if (value < 85) return "High";
    return "Very high";
  }

  function severity(confidence) {
    if (confidence >= 0.85) return "high";
    if (confidence >= 0.65) return "medium";
    return "low";
  }

  function filterAlerts(alerts, options) {
    options = options || {};
    var threshold = thresholdFor(
      options.sensitivity == null ? 50 : options.sensitivity
    );
    var camera = options.cameraId || "all";
    var status = options.status || "all";
    var query = String(options.query || "").trim().toLowerCase();
    return (alerts || []).filter(function (alert) {
      if (alert.confidence < threshold) return false;
      if (camera !== "all" && alert.camera_id !== camera) return false;
      if (status !== "all" && alert.status !== status) return false;
      if (!query) return true;
      var haystack = [
        alert.event_id,
        alert.camera_id,
        alert.camera_name,
        alert.zone,
        alert.reason
      ]
        .concat(alert.track_ids)
        .join(" ")
        .toLowerCase();
      return haystack.indexOf(query) !== -1;
    });
  }

  function countBelowThreshold(alerts, options) {
    options = options || {};
    var threshold = thresholdFor(options.sensitivity == null ? 50 : options.sensitivity);
    return (alerts || []).filter(function (alert) {
      if (options.cameraId && options.cameraId !== "all") {
        if (alert.camera_id !== options.cameraId) return false;
      }
      if (options.status && options.status !== "all") {
        if (alert.status !== options.status) return false;
      }
      return alert.confidence < threshold;
    }).length;
  }

  function mergeAlerts(existing, incoming) {
    var byId = Object.create(null);
    (existing || []).forEach(function (alert) {
      byId[alert.event_id] = alert;
    });
    var added = 0;
    var updated = 0;
    (incoming || []).forEach(function (alert) {
      var current = byId[alert.event_id];
      if (!current) {
        byId[alert.event_id] = alert;
        added += 1;
        return;
      }
      // Never let a stale "new" push overwrite an operator decision.
      var merged = alert;
      if (alert.status === "new" && current.status !== "new") {
        merged = Object.assign({}, alert, {
          status: current.status,
          status_by: current.status_by,
          status_at: current.status_at
        });
      }
      byId[alert.event_id] = merged;
      updated += 1;
    });
    var items = sortNewestFirst(Object.keys(byId).map(function (key) {
      return byId[key];
    }));
    if (items.length > MAX_ALERTS) items = items.slice(0, MAX_ALERTS);
    return { items: items, added: added, updated: updated };
  }

  function decideAlert(alert, decision, actor, at) {
    if (STATUSES.indexOf(decision) === -1 || decision === "new") {
      throw new ContractError(
        "bad_decision",
        "Decision must be confirmed or dismissed.",
        "status"
      );
    }
    if (!alert) {
      throw new ContractError("missing_alert", "No alert selected.");
    }
    if (alert.status !== "new") {
      var conflict = new ContractError(
        "already_decided",
        "Alert " + alert.event_id + " is already " + alert.status + ".",
        "status"
      );
      conflict.current = alert.status;
      conflict.requested = decision;
      throw conflict;
    }
    return Object.assign({}, alert, {
      status: decision,
      status_by: actor || "operator",
      status_at: at || new Date().toISOString()
    });
  }

  function minuteKey(timestamp) {
    var date = new Date(timestamp);
    if (isNaN(date.getTime())) return "unknown";
    return (
      date.getUTCFullYear() +
      "-" +
      String(date.getUTCMonth() + 1).padStart(2, "0") +
      "-" +
      String(date.getUTCDate()).padStart(2, "0") +
      "T" +
      String(date.getUTCHours()).padStart(2, "0") +
      ":" +
      String(date.getUTCMinutes()).padStart(2, "0")
    );
  }

  function timelineGroups(alerts, bucketMinutes) {
    var size = Math.max(1, Number(bucketMinutes) || 1);
    var groups = Object.create(null);
    (alerts || []).forEach(function (alert) {
      var date = new Date(alert.timestamp);
      if (isNaN(date.getTime())) return;
      var minutes = Math.floor(date.getUTCMinutes() / size) * size;
      var key =
        minuteKey(alert.timestamp).slice(0, 14) +
        String(minutes).padStart(2, "0");
      if (!groups[key]) {
        groups[key] = {
          key: key,
          label: String(date.getUTCHours()).padStart(2, "0") + ":" +
            String(minutes).padStart(2, "0"),
          events: [],
          peak: 0,
          newCount: 0
        };
      }
      groups[key].events.push(alert);
      groups[key].peak = Math.max(groups[key].peak, alert.confidence);
      if (alert.status === "new") groups[key].newCount += 1;
    });
    return Object.keys(groups)
      .sort()
      .reverse()
      .map(function (key) {
        var group = groups[key];
        sortNewestFirst(group.events);
        group.count = group.events.length;
        return group;
      });
  }

  function eventOffsetSeconds(timestamp, streamStart) {
    var event = new Date(timestamp).getTime();
    var start = new Date(streamStart).getTime();
    if (isNaN(event) || isNaN(start)) return 0;
    return Math.max(0, Math.round((event - start) / 100) / 10);
  }

  function formatTime(timestamp) {
    var date = new Date(timestamp);
    if (isNaN(date.getTime())) return "--:--:--";
    return date.toISOString().slice(11, 19);
  }

  function formatClock(timestamp) {
    var date = new Date(timestamp);
    if (isNaN(date.getTime())) return "--:--";
    return date.toISOString().slice(11, 16);
  }

  function formatAge(timestamp, now) {
    var then = new Date(timestamp).getTime();
    if (isNaN(then)) return "--";
    var seconds = Math.max(0, Math.round(((now || Date.now()) - then) / 1000));
    if (seconds < 60) return seconds + " s ago";
    if (seconds < 3600) return Math.floor(seconds / 60) + " min ago";
    return Math.floor(seconds / 3600) + " h ago";
  }

  function formatScore(confidence) {
    if (!isFiniteNumber(confidence)) return "--";
    return Math.round(confidence * 100) + "%";
  }

  return {
    ContractError: ContractError,
    STATUSES: STATUSES,
    normaliseAlert: normaliseAlert,
    normalisePage: normalisePage,
    normaliseIdList: normaliseIdList,
    sortNewestFirst: sortNewestFirst,
    thresholdFor: thresholdFor,
    sensitivityLabel: sensitivityLabel,
    severity: severity,
    filterAlerts: filterAlerts,
    countBelowThreshold: countBelowThreshold,
    mergeAlerts: mergeAlerts,
    decideAlert: decideAlert,
    timelineGroups: timelineGroups,
    eventOffsetSeconds: eventOffsetSeconds,
    formatTime: formatTime,
    formatClock: formatClock,
    formatAge: formatAge,
    formatScore: formatScore
  };
});
