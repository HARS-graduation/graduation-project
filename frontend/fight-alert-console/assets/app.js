/* Fight alert console - wiring, rendering and live data.
   All business rules live in fight-model.js; this file handles the DOM. */
(function () {
  "use strict";

  var M = window.FightModel;
  var O = window.FightOverlay;
  var API = window.FightApi;
  var MOCK = window.FightMock;
  var SCENE = window.FIGHT_SCENE || null;

  var qs = new URLSearchParams(window.location.search);
  var mode = qs.get("mode") === "http" ? "http" : "mock";
  var apiBase =
    qs.get("api") ||
    readStorage("fight.apiBase") ||
    "http://127.0.0.1:8000";
  var fail = qs.get("fail") || "";
  var fps = SCENE ? SCENE.camera.fps : 10;
  var frameCount = SCENE ? SCENE.frames.length : 1;
  var duration = (frameCount - 1) / fps;

  function readStorage(key) {
    try {
      return window.localStorage.getItem(key);
    } catch (error) {
      return null;
    }
  }

  function writeStorage(key, value) {
    try {
      window.localStorage.setItem(key, value);
    } catch (error) {
      /* private mode */
    }
  }

  function $(id) {
    return document.getElementById(id);
  }

  function esc(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function clamp(value, min, max) {
    return Math.max(min, Math.min(max, value));
  }

  var storedSensitivity = readStorage("fight.sensitivity.v1");
  var initialSensitivity = qs.has("sensitivity")
    ? Number(qs.get("sensitivity"))
    : storedSensitivity
    ? Number(storedSensitivity)
    : 50;

  var state = {
    alerts: [],
    selectedId: null,
    sensitivity: isFinite(initialSensitivity) ? clamp(initialSensitivity, 0, 100) : 50,
    cameraId: qs.get("camera") || "all",
    status: "all",
    query: "",
    channel: "connecting",
    channelDetail: "",
    pollMs: null,
    latency: null,
    lastSync: null,
    lastError: null,
    wsReason: "",
    frame: clamp(Number(qs.get("frame")) || 0, 0, frameCount - 1),
    playing: qs.get("paused") !== "1",
    speed: 1,
    feedLoaded: false,
    tracking: null,
    trackingError: false,
    overlayPlan: null,
    flashIds: [],
    decidingId: null,
    api: null,
    live: null,
    selectedCameraForFeed: "CAM-002",
    cameras: null
  };

  var dom = {};
  var playerTimer = null;
  var clockTimer = null;
  var trackingSocket = null;
  var trackingRetry = null;
  var trackingToken = 0;
  var searchTimer = null;

  function init() {
    [
      "modePill", "topChannel", "topLatency", "topSync", "wallClock",
      "camCount", "cameraList", "sensitivity", "sensBadge", "thresholdValue",
      "hiddenCount", "feedTitle", "feedMeta", "feedBadge", "feedClock",
      "feed", "overlay", "player", "playerState", "fightBanner", "bannerText",
      "stamp", "camTag", "overlayHint", "streamBanner", "playBtn", "prevBtn",
      "nextBtn", "seek", "timecode", "speed", "liveBtn", "detailEmpty",
      "detailBody", "detailSeverity", "detailTitle", "detailStatus", "detailId",
      "detailScore", "detailTime", "detailCamera", "detailPeople",
      "detailReason", "confirmBtn", "dismissBtn", "copyIdBtn", "decisionNote",
      "alertCount", "statusFilters", "search", "refreshBtn", "simBtn",
      "alertList", "empty", "timeline", "timelineCount", "timelineEmpty",
      "healthBadge", "channelValue", "lastSyncValue", "latencyValue",
      "pollValue", "visibleValue", "errorBox", "errorTitle", "errorText",
      "retryBtn", "channelNote", "footerMode", "toast", "sourceBadge"
    ].forEach(function (id) {
      dom[id] = $(id);
    });

    document.body.dataset.mode = mode;
    dom.modePill.textContent = mode === "http" ? "LIVE API" : "MOCK";
    dom.modePill.classList.toggle("http", mode === "http");
    dom.footerMode.textContent =
      mode === "http"
        ? "backend: " + apiBase
        : "mock data - no persistence";
    dom.simBtn.hidden = mode !== "mock";
    dom.sourceBadge.hidden = mode !== "mock";
    if (mode === "http") {
      dom.feed.style.visibility = "hidden";
      dom.player.classList.add("no-feed");
      dom.playerState.querySelector("p").textContent = "Waiting for tracking frames";
      dom.feedBadge.innerHTML = "<i></i>LIVE";
      dom.feedBadge.classList.remove("mock");
    } else {
      dom.playerState.querySelector("p").textContent = "Loading replay feed";
    }

    if (mode === "mock") {
      state.api = MOCK.createMockApi({
        fail: fail,
        autoLive: qs.get("live") === "1",
        autoLiveMs: Number(qs.get("liveMs")) || 12000,
        actor: "M. Ezzat"
      });
      state.selectedCameraForFeed = "CAM-002";
    } else {
      state.api = API.createHttpApi({
        baseUrl: apiBase,
        pollMs: Number(qs.get("poll")) || 3000,
        timeoutMs: Number(qs.get("timeout")) || 4000,
        wsUrl: qs.get("ws") === "0" ? null : undefined,
        actor: "M. Ezzat"
      });
    }

    dom.sensitivity.value = String(state.sensitivity);
    applySensitivityUi();
    renderCameras();
    bindEvents();
    startClock();
    startPlayer();

    if (mode === "http") connectTracking(state.cameraId === "all" ? "CAM-002" : state.cameraId);
    load({ initial: true }).then(function () {
      startLive();
    });
  }

  /* ---------- data ---------- */

  function load(options) {
    options = options || {};
    dom.refreshBtn.disabled = true;
    return state.api
      .listAlerts({ limit: 200 })
      .then(function (page) {
        var normalised = M.normalisePage(page);
        state.alerts = normalised.items;
        state.latency = page.latencyMs == null ? null : page.latencyMs;
        state.lastSync = Date.now();
        state.lastError = null;
        renderError();
        var requested = qs.get("select");
        if (!state.selectedId || !findAlert(state.selectedId)) {
          var preferred =
            (requested && findAlert(requested)) ||
            visibleAlerts()[0] ||
            state.alerts[0] ||
            null;
          if (preferred) selectEvent(preferred.event_id, { seek: options.initial !== false });
        }
        renderAll();
        document.body.dataset.ready = "1";
        if (mode === "http" && state.api.listCameras) {
          state.api
            .listCameras()
            .then(function (cameras) {
              state.cameras = cameras;
              renderCameras();
            })
            .catch(function () {
              /* the alert-derived camera list stays in use */
            });
        }
        if (options.initial && mode === "mock" && qs.get("frame") == null) {
          var selected = findAlert(state.selectedId);
          if (selected) seekToEvent(selected);
        }
        return state.alerts;
      })
      .catch(function (error) {
        state.lastError = error;
        renderError();
        renderStatus();
        document.body.dataset.ready = "error";
        return null;
      })
      .then(function (result) {
        dom.refreshBtn.disabled = false;
        return result;
      });
  }

  function startLive() {
    state.live = state.api.connectLive({
      onStatus: function (status) {
        state.channel = status.channel;
        state.channelDetail = status.detail || "";
        state.pollMs = status.pollMs;
        if (status.detail && status.detail.indexOf("push_") === 0) {
          state.wsReason = status.detail;
        }
        if (status.detail === "push_ok") state.wsReason = "";
        renderStatus();
      },
      onEvent: function (alert) {
        var wasVisible = visibleAlerts().some(function (item) {
          return item.event_id === alert.event_id;
        });
        var merged = M.mergeAlerts(state.alerts, [alert]);
        state.alerts = merged.items;
        state.lastSync = Date.now();
        if (!state.selectedId) state.selectedId = alert.event_id;
        state.flashIds.push(alert.event_id);
        var isVisible = visibleAlerts().some(function (item) {
          return item.event_id === alert.event_id;
        });
        if (isVisible && !wasVisible) {
          toast(
            "New fight alert on " +
              alert.camera_name +
              " (" +
              M.formatScore(alert.confidence) +
              ")",
            "error"
          );
        } else if (!isVisible) {
          toast("New alert held below the current sensitivity.", "");
        }
        renderAll();
        window.setTimeout(function () {
          state.flashIds = state.flashIds.filter(function (id) {
            return id !== alert.event_id;
          });
        }, 1600);
      },
      onPage: function (page) {
        var normalised = M.normalisePage(page);
        var merged = M.mergeAlerts(state.alerts, normalised.items);
        state.alerts = merged.items;
        state.latency = page.latencyMs == null ? state.latency : page.latencyMs;
        state.lastSync = Date.now();
        state.lastError = null;
        renderError();
        if (!state.selectedId) {
          var first = visibleAlerts()[0];
          if (first) state.selectedId = first.event_id;
        }
        renderAll();
        document.body.dataset.ready = "1";
        if (mode === "http" && state.api.listCameras) {
          state.api
            .listCameras()
            .then(function (cameras) {
              state.cameras = cameras;
              renderCameras();
            })
            .catch(function () {
              /* the alert-derived camera list stays in use */
            });
        }
      },
      onError: function (error) {
        if (
          error &&
          (error.code === "bad_push_json" || error.name === "ContractError")
        ) {
          toast("Malformed live message ignored: " + error.message, "error");
          return;
        }
        state.lastError = error;
        renderError();
        renderStatus();
      }
    });
  }

  function findAlert(id) {
    for (var index = 0; index < state.alerts.length; index += 1) {
      if (state.alerts[index].event_id === id) return state.alerts[index];
    }
    return null;
  }

  function selectedAlert() {
    return state.selectedId ? findAlert(state.selectedId) : null;
  }

  function visibleAlerts() {
    return M.filterAlerts(state.alerts, {
      sensitivity: state.sensitivity,
      cameraId: state.cameraId,
      status: state.status,
      query: state.query
    });
  }

  /* ---------- actions ---------- */

  function selectEvent(id, options) {
    options = options || {};
    var alert = findAlert(id);
    if (!alert) return;
    state.selectedId = id;
    state.selectedCameraForFeed = alert.camera_id;
    if (mode === "http" && state.cameraId === "all") {
      connectTracking(alert.camera_id);
    }
    if (mode === "mock" && options.seek !== false) seekToEvent(alert);
    renderAll();
  }

  function seekToEvent(alert) {
    if (!SCENE) return;
    var offset =
      alert.offset_s != null
        ? alert.offset_s
        : M.eventOffsetSeconds(alert.timestamp, SCENE.camera.stream_start);
    state.frame = clamp(Math.round(offset * fps), 0, frameCount - 1);
    state.playing = false;
    dom.playBtn.textContent = "Play";
    renderFeed();
  }

  function decide(id, decision) {
    var alert = findAlert(id);
    if (!alert) return;
    if (alert.status !== "new") {
      toast("This alert is already " + alert.status + ".", "");
      return;
    }
    state.decidingId = id;
    renderDecisionState();
    state.api
      .decide(id, decision)
      .then(function (updated) {
        var merged = M.mergeAlerts(state.alerts, [updated]);
        state.alerts = merged.items;
        state.lastError = null;
        renderError();
        toast(
          "Alert " +
            (decision === "confirmed" ? "confirmed" : "dismissed") +
            ": " +
            id,
          "ok"
        );
        renderAll();
      })
      .catch(function (error) {
        if (error && error.status === 409) {
          toast("Already decided by another operator. Refreshing.", "error");
          load();
        } else {
          state.lastError = error;
          renderError();
          toast(describeError(error).title, "error");
          renderStatus();
        }
      })
      .then(function () {
        state.decidingId = null;
        renderDecisionState();
      });
  }

  function setSensitivity(value) {
    state.sensitivity = clamp(Number(value) || 0, 0, 100);
    writeStorage("fight.sensitivity.v1", String(state.sensitivity));
    dom.sensitivity.value = String(state.sensitivity);
    applySensitivityUi();
    renderAll();
  }

  function setStatusFilter(status) {
    state.status = status;
    Array.prototype.forEach.call(
      dom.statusFilters.querySelectorAll(".chip"),
      function (chip) {
        chip.classList.toggle("on", chip.dataset.status === status);
      }
    );
    renderAll();
  }

  function setCamera(cameraId) {
    state.cameraId = cameraId;
    if (mode === "http") {
      connectTracking(cameraId === "all" ? "CAM-002" : cameraId);
    }
    if (cameraId !== "all") state.selectedCameraForFeed = cameraId;
    renderCameras();
    renderAll();
  }

  /* ---------- rendering ---------- */

  function applySensitivityUi() {
    var threshold = M.thresholdFor(state.sensitivity);
    dom.sensBadge.textContent = M.sensitivityLabel(state.sensitivity);
    dom.thresholdValue.textContent = Math.round(threshold * 100) + "%";
    Array.prototype.forEach.call(
      dom.sensitivity.parentNode.querySelectorAll("[data-sens]"),
      function (button) {
        button.classList.toggle(
          "on",
          Math.abs(Number(button.dataset.sens) - state.sensitivity) < 1
        );
      }
    );
  }

  function renderAll() {
    renderCameras();
    renderAlerts();
    renderTimeline();
    renderDetail();
    renderFeed();
    renderOverlay();
    renderStatus();
  }

  function cameraList() {
    if (mode === "mock") return MOCK.CAMERAS;
    if (state.cameras && state.cameras.length) return state.cameras;
    return camerasFromAlerts();
  }

  function renderCameras() {
    var cameras = cameraList();
    var base = M.filterAlerts(state.alerts, {
      sensitivity: state.sensitivity,
      cameraId: "all",
      status: state.status,
      query: state.query
    });
    var counts = {};
    base.forEach(function (alert) {
      counts[alert.camera_id] = (counts[alert.camera_id] || 0) + 1;
    });
    var html =
      '<button class="cam ' +
      (state.cameraId === "all" ? "sel" : "") +
      '" type="button" data-cam="all"><i></i><span class="name">All cameras' +
      '<span class="sub">' +
      cameras.length +
      " registered</span></span><b>" +
      base.length +
      "</b></button>";
    cameras.forEach(function (camera) {
      var count = counts[camera.camera_id] || 0;
      html +=
        '<button class="cam ' +
        (camera.status || "online") +
        " " +
        (state.cameraId === camera.camera_id ? "sel" : "") +
        '" type="button" data-cam="' +
        esc(camera.camera_id) +
        '"><i></i><span class="name">' +
        esc(camera.name) +
        '<span class="sub">' +
        esc(camera.zone || "") +
        " &middot; " +
        esc(camera.camera_id) +
        "</span></span><b>" +
        count +
        "</b></button>";
    });
    dom.cameraList.innerHTML = html;
    dom.camCount.textContent = String(cameras.length);
  }

  function camerasFromAlerts() {
    var byId = {};
    state.alerts.forEach(function (alert) {
      if (!byId[alert.camera_id]) {
        byId[alert.camera_id] = {
          camera_id: alert.camera_id,
          name: alert.camera_name || alert.camera_id,
          zone: alert.zone || "",
          status: "online"
        };
      }
    });
    var list = Object.keys(byId).map(function (key) {
      return byId[key];
    });
    if (!list.length) {
      list = [
        { camera_id: "CAM-001", name: "Main Gate", zone: "Outdoor", status: "online" },
        { camera_id: "CAM-002", name: "Main Corridor", zone: "Building A", status: "online" },
        { camera_id: "CAM-003", name: "Lab Block", zone: "Building B", status: "online" },
        { camera_id: "CAM-004", name: "Parking", zone: "Outdoor", status: "online" }
      ];
    }
    return list.sort(function (a, b) {
      return a.camera_id.localeCompare(b.camera_id);
    });
  }

  function renderAlerts() {
    var list = visibleAlerts();
    var hidden = M.countBelowThreshold(state.alerts, {
      sensitivity: state.sensitivity,
      cameraId: state.cameraId,
      status: state.status
    });
    dom.alertCount.textContent =
      list.length + " shown / " + state.alerts.length + " loaded";
    dom.hiddenCount.textContent =
      hidden === 1
        ? "1 alert below this threshold"
        : hidden + " alerts below this threshold";
    dom.empty.hidden = list.length > 0;
    dom.alertList.innerHTML = list
      .map(function (alert) {
        var severity = M.severity(alert.confidence);
        var selected = alert.event_id === state.selectedId;
        var flash = state.flashIds.indexOf(alert.event_id) !== -1;
        var people =
          alert.track_ids.length > 1
            ? esc(alert.track_ids[0]) + " +" + (alert.track_ids.length - 1)
            : alert.track_ids.length
            ? esc(alert.track_ids[0])
            : "not linked";
        var actions =
          alert.status === "new"
            ? '<div class="row">' +
              '<button class="mini ok" type="button" data-decision="confirmed" data-id="' +
              esc(alert.event_id) +
              '">Confirm</button>' +
              '<button class="mini no" type="button" data-decision="dismissed" data-id="' +
              esc(alert.event_id) +
              '">Dismiss</button></div>'
            : '<span class="badge-status">' +
              (alert.status === "confirmed" ? "Confirmed" : "Dismissed") +
              "</span>";
        return (
          '<article class="alert ' +
          alert.status +
          " " +
          severity +
          (selected ? " selected" : "") +
          (flash ? " flash" : "") +
          '" data-id="' +
          esc(alert.event_id) +
          '">' +
          '<button class="alert-main" type="button" data-select="' +
          esc(alert.event_id) +
          '" aria-label="Inspect fight alert ' +
          esc(alert.event_id) +
          '">' +
          '<span class="alert-top">' +
          '<span class="alert-time">' +
          M.formatTime(alert.timestamp) +
          "</span>" +
          '<span class="alert-title">' +
          esc(alert.camera_name) +
          " <em>" +
          esc(alert.camera_id) +
          "</em></span>" +
          '<span class="alert-score ' +
          severity +
          '">' +
          M.formatScore(alert.confidence) +
          "</span></span>" +
          '<span class="alert-meta">' +
          '<span class="people"><i></i>' +
          people +
          "</span>" +
          '<span class="alert-reason">' +
          esc(alert.reason || "no reason supplied") +
          "</span></span>" +
          "</button>" +
          '<div class="alert-actions">' +
          actions +
          "</div></article>"
        );
      })
      .join("");
    renderDecisionState();
  }

  function renderTimeline() {
    var groups = M.timelineGroups(visibleAlerts(), 1);
    var total = groups.reduce(function (sum, group) {
      return sum + group.count;
    }, 0);
    dom.timelineCount.textContent =
      total + (total === 1 ? " event" : " events");
    dom.timelineEmpty.hidden = groups.length > 0;
    dom.timeline.innerHTML = groups
      .map(function (group) {
        return (
          '<div class="tgroup"><div class="tlabel"><b>' +
          group.label +
          "</b><span>" +
          group.count +
          (group.count === 1 ? " event" : " events") +
          (group.newCount ? " &middot; " + group.newCount + " new" : "") +
          "</span></div>" +
          group.events
            .map(function (alert) {
              return (
                '<button class="tevent ' +
                alert.status +
                (alert.event_id === state.selectedId ? " selected" : "") +
                '" type="button" data-select="' +
                esc(alert.event_id) +
                '"><i></i><span class="tcol"><span class="tt">Fight &middot; ' +
                esc(alert.camera_name) +
                '</span><span class="ts">' +
                M.formatTime(alert.timestamp) +
                " &middot; " +
                esc(alert.event_id) +
                "</span></span><b>" +
                M.formatScore(alert.confidence) +
                "</b></button>"
              );
            })
            .join("") +
          "</div>"
        );
      })
      .join("");
  }

  function renderDetail() {
    var alert = selectedAlert();
    dom.detailEmpty.hidden = !!alert;
    dom.detailBody.hidden = !alert;
    if (!alert) return;
    var severity = M.severity(alert.confidence);
    dom.detailSeverity.textContent =
      severity === "high" ? "HIGH" : severity === "medium" ? "MEDIUM" : "LOW";
    dom.detailSeverity.className = "severity " + severity;
    dom.detailTitle.textContent = "Fight on " + alert.camera_name;
    dom.detailStatus.textContent =
      alert.status === "new"
        ? "New"
        : alert.status === "confirmed"
        ? "Confirmed"
        : "Dismissed";
    dom.detailStatus.className = "status-badge " + alert.status;
    dom.detailId.textContent = alert.event_id;
    dom.detailScore.textContent = M.formatScore(alert.confidence);
    dom.detailTime.textContent =
      M.formatTime(alert.timestamp) + " UTC";
    dom.detailCamera.textContent = alert.camera_id;
    dom.detailPeople.textContent = alert.track_ids.length
      ? alert.track_ids.join(", ")
      : "not linked to a track";
    dom.detailReason.textContent =
      alert.reason || "No reason supplied by the fight pipeline.";
    renderDecisionState();
  }

  function renderDecisionState() {
    var alert = selectedAlert();
    if (!alert) return;
    var isNew = alert.status === "new";
    var busy = state.decidingId === alert.event_id;
    dom.confirmBtn.disabled = !isNew || busy;
    dom.dismissBtn.disabled = !isNew || busy;
    if (busy) {
      dom.decisionNote.textContent = "Saving decision...";
    } else if (alert.status === "new") {
      dom.decisionNote.textContent = "Awaiting operator decision";
    } else {
      dom.decisionNote.textContent =
        (alert.status === "confirmed" ? "Confirmed" : "Dismissed") +
        (alert.status_by ? " by " + alert.status_by : "") +
        (alert.status_at ? " at " + M.formatTime(alert.status_at) : "");
    }
  }

  function renderStatus() {
    var channel = state.channel;
    var label =
      channel === "live"
        ? "Live push"
        : channel === "mock_live"
        ? "Mock stream"
        : channel === "polling"
        ? "Polling"
        : channel === "connecting"
        ? "Connecting"
        : "Offline";
    dom.topChannel.textContent = label;
    dom.channelValue.textContent = label;
    dom.topLatency.textContent =
      state.latency == null ? "-- ms" : state.latency + " ms";
    dom.latencyValue.textContent =
      state.latency == null ? "-- ms" : state.latency + " ms";
    dom.lastSyncValue.textContent = state.lastSync
      ? M.formatAge(state.lastSync, Date.now())
      : "--";
    dom.topSync.textContent = state.lastSync
      ? M.formatAge(state.lastSync, Date.now())
      : "--";
    dom.pollValue.textContent =
      mode === "mock"
        ? "n/a"
        : channel === "live"
        ? "push"
        : state.pollMs
        ? formatPoll(state.pollMs)
        : "--";
    var visible = visibleAlerts().length;
    dom.visibleValue.textContent = visible + " / " + state.alerts.length;

    dom.healthBadge.className = "";
    if (state.lastError) {
      dom.healthBadge.textContent = "degraded";
      dom.healthBadge.classList.add("bad");
    } else if (channel === "live" || channel === "mock_live") {
      dom.healthBadge.textContent = "healthy";
      dom.healthBadge.classList.add("ok");
    } else if (channel === "polling" || channel === "connecting") {
      dom.healthBadge.textContent = "fallback";
      dom.healthBadge.classList.add("warn");
    } else {
      dom.healthBadge.textContent = "offline";
      dom.healthBadge.classList.add("bad");
    }

    var stale =
      state.lastSync &&
      channel === "polling" &&
      Date.now() - state.lastSync > Math.max(15000, (state.pollMs || 3000) * 4);
    if (stale && !state.lastError) {
      dom.healthBadge.textContent = "stale";
      dom.healthBadge.className = "warn";
      dom.channelNote.textContent =
        "Live updates paused: no successful poll for " +
        Math.round((Date.now() - state.lastSync) / 1000) +
        " s. Last data stays on screen.";
    } else if (state.wsReason) {
      dom.channelNote.textContent =
        "Push channel unavailable (" +
        state.wsReason +
        "). Polling every " +
        formatPoll(state.pollMs || 3000) +
        "; no data is lost. Push is delivered by F4.4 when it lands.";
    } else if (channel === "polling") {
      dom.channelNote.textContent =
        "Polling every " +
        formatPoll(state.pollMs || 3000) +
        ". New alerts appear without a manual refresh.";
    } else if (channel === "live") {
      dom.channelNote.textContent =
        "Connected to /api/v1/ws/alerts. New fights are pushed without a refresh.";
    } else if (channel === "mock_live") {
      dom.channelNote.textContent =
        "Mock stream. Use Simulate live alert to exercise the new-alert path.";
    } else {
      dom.channelNote.textContent =
        "Trying the push channel, then falling back to polling.";
    }
    renderError();
  }

  function formatPoll(ms) {
    if (ms < 1000) return Math.round(ms) + " ms";
    var seconds = ms / 1000;
    return (seconds % 1 === 0 ? String(seconds) : seconds.toFixed(1)) + " s";
  }

  function renderError() {
    var error = state.lastError;
    if (!error) {
      dom.errorBox.hidden = true;
      return;
    }
    var described = describeError(error);
    dom.errorBox.hidden = false;
    dom.errorTitle.textContent = described.title;
    dom.errorText.textContent = described.text;
  }

  function describeError(error) {
    if (!error) return { title: "Unknown error", text: "No details available." };
    if (error.name === "ContractError") {
      return {
        title: "Contract error",
        text:
          (error.message || "The payload did not match the alert contract.") +
          (error.field ? " Field: " + error.field + "." : "") +
          " Check docs/api-contract.md and the F3.1/F4.1 definition."
      };
    }
    if (error.kind === "network") {
      return {
        title: "Backend unreachable",
        text:
          "Start the API with: cd backend; uvicorn app.main:app --port 8000. " +
          "Serve this console from http://localhost:5173 so CORS allows it. " +
          "The last loaded alerts stay on screen."
      };
    }
    if (error.kind === "timeout") {
      return {
        title: "API timeout",
        text:
          "The alerts API did not answer within the client timeout. " +
          "The last data stays on screen; retry or check the backend logs."
      };
    }
    if (error.status === 401 || error.status === 403) {
      return {
        title: "Not authorised",
        text:
          "The API rejected the request. Check X-API-Key / operator credentials, then retry."
      };
    }
    if (error.status === 404) {
      return {
        title: "Alert not found",
        text: "The alert no longer exists. Refresh the list to resynchronise."
      };
    }
    if (error.status >= 500) {
      return {
        title: "Server error",
        text:
          "The backend returned " +
          error.status +
          ". Check the uvicorn log. The last loaded alerts stay on screen."
      };
    }
    return {
      title: "Request failed",
      text: error.message || "Unexpected error while calling the alerts API."
    };
  }

  function renderFeed() {
    if (mode === "mock" && SCENE) {
      var frame = SCENE.frames[Math.floor(state.frame)];
      if (!frame) return;
      var src = "frames/" + frame.file;
      if (dom.feed.getAttribute("src") !== src) {
        dom.feed.setAttribute("src", src);
      }
      var selected = selectedAlert();
      var camera = selected
        ? { id: selected.camera_id, name: selected.camera_name, zone: selected.zone }
        : cameraMeta(state.cameraId === "all" ? "CAM-002" : state.cameraId);
      dom.feedTitle.textContent = camera.name || "Camera";
      dom.feedMeta.textContent =
        (camera.zone ? camera.zone + " · " : "") +
        (camera.id || camera.camera_id) +
        (camera.id === "CAM-002"
          ? " · replay feed CAM-002"
          : " · replay scene recorded on CAM-002");
      dom.camTag.textContent = camera.id || camera.camera_id;
      var seconds = Math.floor(state.frame) / fps;
      dom.stamp.textContent = "2026-12-08 10:15:" + String(Math.floor(seconds)).padStart(2, "0");
      dom.feedClock.textContent = M.formatTime(
        new Date(
          new Date(SCENE.camera.stream_start).getTime() + seconds * 1000
        ).toISOString()
      );
      dom.seek.max = String(duration);
      dom.seek.value = String(Math.round(seconds * 10) / 10);
      dom.timecode.textContent =
        "00:" +
        String(Math.floor(seconds)).padStart(2, "0") +
        "." +
        Math.floor((seconds % 1) * 10) +
        " / 00:" +
        String(Math.floor(duration)).padStart(2, "0") +
        "." +
        Math.floor((duration % 1) * 10);
      dom.playerState.classList.toggle("hidden", state.feedLoaded);
      dom.feedBadge.innerHTML = "<i></i>REPLAY";
      dom.feedBadge.classList.add("live");
      dom.feedBadge.classList.remove("mock");
    } else {
      var selectedHttp = selectedAlert();
      var feedCamera = selectedHttp
        ? cameraMeta(selectedHttp.camera_id)
        : cameraMeta(state.cameraId === "all" ? "CAM-002" : state.cameraId);
      dom.feedTitle.textContent = feedCamera.name;
      dom.feedMeta.textContent =
        (state.tracking
          ? "live tracking · " + state.tracking.camera_id
          : "waiting for tracking frames") +
        (feedCamera.id ? " · " + feedCamera.id : "") +
        (state.trackingError ? " · stream unavailable" : "");
      dom.camTag.textContent = feedCamera.id;
      dom.stamp.textContent = state.tracking
        ? M.formatTime(state.tracking.timestamp)
        : "--:--:--";
      dom.feedClock.textContent = state.tracking
        ? M.formatTime(state.tracking.timestamp)
        : "--:--:--";
      dom.playerState.classList.toggle("hidden", !!state.tracking);
      dom.streamBanner.hidden = !state.trackingError;
      if (state.trackingError) {
        dom.streamBanner.textContent =
          "Tracking stream unavailable. Reconnecting; event snapshot boxes stay visible.";
      }
      dom.seek.disabled = true;
      dom.playBtn.disabled = true;
    }
  }

  function cameraMeta(cameraId) {
    var cameras = cameraList();
    for (var index = 0; index < cameras.length; index += 1) {
      if (cameras[index].camera_id === cameraId) {
        return {
          id: cameras[index].camera_id,
          name: cameras[index].name,
          zone: cameras[index].zone
        };
      }
    }
    return { id: cameraId, name: cameraId, zone: "" };
  }

  function overlayTracks() {
    if (mode === "mock" && SCENE) {
      var frame = SCENE.frames[Math.floor(state.frame)];
      return frame ? frame.tracks : [];
    }
    if (state.tracking && Array.isArray(state.tracking.tracks)) {
      return state.tracking.tracks;
    }
    var alert = selectedAlert();
    return alert && alert.tracks.length ? alert.tracks : [];
  }

  function renderOverlay() {
    var canvas = dom.overlay;
    var rect = dom.player.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    var dpr = window.devicePixelRatio || 1;
    if (canvas.width !== Math.round(rect.width * dpr) || canvas.height !== Math.round(rect.height * dpr)) {
      canvas.width = Math.round(rect.width * dpr);
      canvas.height = Math.round(rect.height * dpr);
    }
    var ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    var alert = selectedAlert();
    var involved = alert ? alert.track_ids : [];
    var tracks = overlayTracks();
    var frameW = SCENE ? SCENE.camera.width : state.tracking && state.tracking.frame_width ? state.tracking.frame_width : 960;
    var frameH = SCENE ? SCENE.camera.height : state.tracking && state.tracking.frame_height ? state.tracking.frame_height : 540;
    var plan = O.plan({
      tracks: tracks,
      involvedIds: involved,
      frameW: frameW,
      frameH: frameH,
      cssW: rect.width,
      cssH: rect.height
    });
    state.overlayPlan = plan;
    O.draw(ctx, plan, {
      cssW: rect.width,
      cssH: rect.height,
      pulse: 0.5 + 0.5 * Math.sin(Date.now() / 320)
    });

    var hasTracks = plan.boxes.length > 0;
    dom.overlayHint.hidden = hasTracks && alert && involved.length > 0;
    if (!hasTracks) {
      dom.overlayHint.hidden = false;
      dom.overlayHint.textContent =
        mode === "http" && !state.tracking
          ? "No live tracking frame yet. The overlay draws boxes as soon as the camera stream starts."
          : "No tracking boxes in this frame.";
    } else if (!alert || !involved.length) {
      dom.overlayHint.hidden = false;
      dom.overlayHint.textContent =
        "Select a fight alert to highlight the involved persons.";
    }
    if (alert && involved.length && alert.status === "new") {
      dom.fightBanner.hidden = false;
      dom.bannerText.textContent =
        involved.length +
        " involved · " +
        M.formatScore(alert.confidence) +
        " · " +
        alert.camera_id;
    } else {
      dom.fightBanner.hidden = true;
    }
    if (plan.invalidCount) {
      dom.overlayHint.hidden = false;
      dom.overlayHint.textContent =
        plan.invalidCount + " tracking box(es) had invalid coordinates and were skipped.";
    }
  }

  function renderFeedMeta() {
    renderFeed();
  }

  /* ---------- player ---------- */

  function startPlayer() {
    playerTimer = window.setInterval(function () {
      if (mode !== "mock" || !SCENE) return;
      if (state.playing) {
        state.frame = (state.frame + state.speed) % frameCount;
        renderFeed();
        renderOverlay();
      }
    }, 100);
  }

  function togglePlay() {
    if (mode !== "mock") return;
    state.playing = !state.playing;
    dom.playBtn.textContent = state.playing ? "Pause" : "Play";
  }

  function step(delta) {
    if (mode !== "mock") return;
    state.playing = false;
    dom.playBtn.textContent = "Play";
    state.frame = clamp(state.frame + delta, 0, frameCount - 1);
    renderFeed();
    renderOverlay();
  }

  function seekToLive() {
    if (mode !== "mock") {
      load();
      return;
    }
    var newest = state.alerts[0];
    if (newest) {
      selectEvent(newest.event_id, { seek: true });
    }
    state.playing = true;
    dom.playBtn.textContent = "Pause";
  }

  /* ---------- tracking websocket (HTTP mode) ---------- */

  function connectTracking(cameraId) {
    if (mode !== "http" || !cameraId) return;
    trackingToken += 1;
    var token = trackingToken;
    if (trackingSocket) {
      try {
        trackingSocket.onclose = null;
        trackingSocket.close();
      } catch (error) {
        /* ignore */
      }
      trackingSocket = null;
    }
    if (trackingRetry) {
      window.clearTimeout(trackingRetry);
      trackingRetry = null;
    }
    state.tracking = null;
    state.trackingError = false;
    renderFeed();
    renderOverlay();
    var url =
      apiBase.replace(/^http/, "ws").replace(/\/$/, "") +
      "/api/v1/ws/tracking/" +
      encodeURIComponent(cameraId);
    try {
      trackingSocket = new WebSocket(url);
    } catch (error) {
      state.trackingError = true;
      scheduleTrackingRetry(cameraId, token);
      return;
    }
    trackingSocket.onopen = function () {
      if (token !== trackingToken) return;
      state.trackingError = false;
      renderFeed();
    };
    trackingSocket.onmessage = function (event) {
      if (token !== trackingToken) return;
      var frame;
      try {
        frame = JSON.parse(event.data);
      } catch (error) {
        return;
      }
      if (!frame || !Array.isArray(frame.tracks)) return;
      state.tracking = frame;
      state.trackingError = false;
      state.lastSync = Date.now();
      renderFeed();
      renderOverlay();
      renderStatus();
    };
    trackingSocket.onerror = function () {
      if (token !== trackingToken) return;
      state.trackingError = true;
      renderFeed();
    };
    trackingSocket.onclose = function () {
      if (token !== trackingToken) return;
      trackingSocket = null;
      state.trackingError = true;
      renderFeed();
      renderOverlay();
      scheduleTrackingRetry(cameraId, token);
    };
  }

  function scheduleTrackingRetry(cameraId, token) {
    if (token !== trackingToken) return;
    if (trackingRetry) window.clearTimeout(trackingRetry);
    trackingRetry = window.setTimeout(function () {
      if (token === trackingToken) connectTracking(cameraId);
    }, 6000);
  }

  /* ---------- clock, watchdog, toast ---------- */

  function startClock() {
    clockTimer = window.setInterval(function () {
      var now = new Date();
      dom.wallClock.textContent = now.toLocaleTimeString("en-GB", { hour12: false });
      if (state.lastSync) {
        dom.topSync.textContent = M.formatAge(state.lastSync, now.getTime());
      }
      renderStatus();
      if (mode === "mock" && state.playing) {
        renderOverlay();
      }
    }, 1000);
  }

  function toast(message, kind) {
    dom.toast.textContent = message;
    dom.toast.className = "toast show" + (kind ? " " + kind : "");
    window.clearTimeout(toast.timer);
    toast.timer = window.setTimeout(function () {
      dom.toast.className = "toast";
    }, 3000);
  }

  /* ---------- events ---------- */

  function bindEvents() {
    dom.cameraList.addEventListener("click", function (event) {
      var button = event.target.closest("[data-cam]");
      if (!button) return;
      setCamera(button.dataset.cam);
    });

    dom.sensitivity.addEventListener("input", function () {
      setSensitivity(Number(dom.sensitivity.value));
    });
    dom.presets = document.getElementById("presets");
    dom.presets.addEventListener("click", function (event) {
      var button = event.target.closest("[data-sens]");
      if (!button) return;
      setSensitivity(Number(button.dataset.sens));
    });

    dom.statusFilters.addEventListener("click", function (event) {
      var chip = event.target.closest("[data-status]");
      if (!chip) return;
      setStatusFilter(chip.dataset.status);
    });

    dom.alertList.addEventListener("click", function (event) {
      var decision = event.target.closest("[data-decision]");
      if (decision) {
        event.stopPropagation();
        decide(decision.dataset.id || state.selectedId, decision.dataset.decision);
        return;
      }
      var select = event.target.closest("[data-select]");
      if (select) selectEvent(select.dataset.select);
    });

    dom.timeline.addEventListener("click", function (event) {
      var select = event.target.closest("[data-select]");
      if (select) selectEvent(select.dataset.select);
    });

    dom.detailBody.addEventListener("click", function (event) {
      var decision = event.target.closest("[data-decision]");
      if (decision && state.selectedId) decide(state.selectedId, decision.dataset.decision);
    });

    dom.search.addEventListener("input", function () {
      window.clearTimeout(searchTimer);
      searchTimer = window.setTimeout(function () {
        state.query = dom.search.value;
        renderAll();
      }, 140);
    });

    dom.refreshBtn.addEventListener("click", function () {
      load();
    });
    dom.retryBtn.addEventListener("click", function () {
      state.lastError = null;
      renderError();
      load();
    });
    dom.simBtn.addEventListener("click", function () {
      if (state.live && state.live.trigger) {
        state.live.trigger();
      } else {
        toast("Live push is only available in mock mode.", "");
      }
    });

    dom.copyIdBtn.addEventListener("click", function () {
      var alert = selectedAlert();
      if (!alert) return;
      var text = alert.event_id;
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(
          function () { toast("Copied " + text, "ok"); },
          function () { toast("Copy failed. Event ID: " + text, "error"); }
        );
      } else {
        toast("Event ID: " + text, "");
      }
    });

    dom.playBtn.addEventListener("click", togglePlay);
    dom.prevBtn.addEventListener("click", function () { step(-1); });
    dom.nextBtn.addEventListener("click", function () { step(1); });
    dom.seek.addEventListener("input", function () {
      state.playing = false;
      dom.playBtn.textContent = "Play";
      state.frame = clamp(Math.round(Number(dom.seek.value) * fps), 0, frameCount - 1);
      renderFeed();
      renderOverlay();
    });
    dom.speed.addEventListener("change", function () {
      state.speed = Number(dom.speed.value) || 1;
    });
    dom.liveBtn.addEventListener("click", seekToLive);

    dom.feed.addEventListener("load", function () {
      state.feedLoaded = true;
      dom.playerState.classList.add("hidden");
    });
    dom.feed.addEventListener("error", function () {
      state.feedLoaded = false;
      dom.playerState.classList.remove("hidden");
      dom.playerState.querySelector("p").textContent = "Replay frame failed to load";
    });

    dom.overlay.addEventListener("click", function (event) {
      var rect = dom.overlay.getBoundingClientRect();
      var hit = O.hitTest(
        state.overlayPlan,
        event.clientX - rect.left,
        event.clientY - rect.top
      );
      if (!hit) return;
      toast(
        hit.track_id + (hit.kind === "involved" ? " is involved in this fight" : " is nearby, not involved"),
        ""
      );
    });

    window.addEventListener("resize", function () {
      renderOverlay();
    });

    document.addEventListener("keydown", function (event) {
      if (event.target && event.target.matches && event.target.matches("input, textarea, select")) return;
      if (event.key === " ") {
        event.preventDefault();
        togglePlay();
      } else if (event.key === "ArrowLeft") {
        event.preventDefault();
        step(-1);
      } else if (event.key === "ArrowRight") {
        event.preventDefault();
        step(1);
      } else if (event.key === "ArrowUp" || event.key === "ArrowDown") {
        event.preventDefault();
        moveSelection(event.key === "ArrowUp" ? -1 : 1);
      } else if (event.key === "Escape") {
        state.selectedId = null;
        state.playing = true;
        dom.playBtn.textContent = "Pause";
        renderAll();
      }
    });

    window.addEventListener("beforeunload", function () {
      window.clearInterval(playerTimer);
      window.clearInterval(clockTimer);
      if (state.live) state.live.stop();
      if (trackingSocket) trackingSocket.close();
    });
  }

  function moveSelection(direction) {
    var list = visibleAlerts();
    if (!list.length) return;
    var index = -1;
    list.forEach(function (alert, position) {
      if (alert.event_id === state.selectedId) index = position;
    });
    var next = clamp(index + direction, 0, list.length - 1);
    selectEvent(list[next].event_id);
  }

  /* ---------- test / automation hooks ---------- */

  window.__fightConsole = {
    state: state,
    select: selectEvent,
    decide: decide,
    setSensitivity: setSensitivity,
    setCamera: setCamera,
    setStatus: setStatusFilter,
    reload: load,
    visible: visibleAlerts,
    selected: selectedAlert,
    overlayPlan: function () { return state.overlayPlan; },
    triggerLive: function () {
      return state.live && state.live.trigger ? state.live.trigger() : null;
    }
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
