/* Tracking console - app shell, state and UI wiring. */

(function (global) {
  "use strict";

  var doc = global.document;

  function $(selector, root) {
    return (root || doc).querySelector(selector);
  }

  function node(tag, className, text) {
    var element = doc.createElement(tag);
    if (className) element.className = className;
    if (text != null) element.textContent = text;
    return element;
  }

  function pad(n, width) {
    var s = String(n);
    while (s.length < width) s = "0" + s;
    return s;
  }

  function clock(seconds) {
    var m = Math.floor(seconds / 60);
    var s = seconds - m * 60;
    return pad(m, 2) + ":" + (s < 10 ? "0" : "") + s.toFixed(1);
  }

  function clamp(value, min, max) {
    return Math.max(min, Math.min(max, value));
  }

  function create(options) {
    options = options || {};
    var params = new URLSearchParams(global.location ? global.location.search : "");

    var state = {
      cameras: [],
      cameraId: options.cameraId || params.get("camera") || "CAM-01",
      session: null,
      frame: 0,
      elapsed: 0,
      playing: options.autoplay !== false && params.get("paused") !== "1",
      speed: 1,
      filter: { cls: "all", conf: 0, state: "all" },
      selected: null,
      loading: true,
      error: null,
      boxes: [],
      labels: [],
      drawMs: 0
    };

    var api = options.api || global.TrackingAPI.create({
      mode: params.get("api") === "http" ? "http" : "mock",
      scenario: options.scenario || params.get("scenario") || "baseline",
      fail: options.fail || params.get("fail") || "",
      baseUrl: options.baseUrl || ""
    });

    var player = null;
    var raf = 0;
    var lastTick = 0;
    var keyHandler = null;
    var resizeHandler = null;

    var el = {
      player: $("#player"),
      feed: $("#feed"),
      overlay: $("#overlay"),
      playerState: $("#playerState"),
      playerStateText: $("#playerState p"),
      stamp: $("#camStamp"),
      feedCam: $("#feedCam"),
      banner: $("#streamBanner"),
      camName: $("#camName"),
      camMeta: $("#camMeta"),
      resBadge: $("#resBadge"),
      fpsBadge: $("#fpsBadge"),
      liveBadge: $("#liveBadge"),
      cameraList: $("#cameraList"),
      camCount: $("#camCount"),
      scenarioCount: $("#scenarioCount"),
      playBtn: $("#playBtn"),
      prevBtn: $("#prevBtn"),
      nextBtn: $("#nextBtn"),
      timeline: $("#timeline"),
      timecode: $("#timecode"),
      speed: $("#speed"),
      liveBtn: $("#liveBtn"),
      inView: $("#inView"),
      frameNo: $("#frameNo"),
      frameMax: $("#frameMax"),
      drawMs: $("#drawMs"),
      scenarioNote: $("#scenarioNote"),
      eventList: $("#eventList"),
      eventCount: $("#eventCount"),
      trackList: $("#trackList"),
      trackSummary: $("#trackSummary"),
      emptyList: $("#emptyList"),
      inspector: $("#inspector"),
      clearSel: $("#clearSel"),
      classFilter: $("#classFilter"),
      confFilter: $("#confFilter"),
      confValue: $("#confValue"),
      stateFilter: $("#stateFilter"),
      apiLatency: $("#apiLatency"),
      updatedAgo: $("#updatedAgo"),
      wallClock: $("#wallClock"),
      errorPanel: $("#errorPanel"),
      errorCode: $("#errorCode"),
      errorTitle: $("#errorTitle"),
      errorMsg: $("#errorMsg"),
      errorDetail: $("#errorDetail")
    };

    function frames() {
      return state.session ? state.session.frames : [];
    }

    function currentObjects() {
      var list = frames();
      if (!list.length) return [];
      return list[clamp(state.frame, 0, list.length - 1)].objects;
    }

    function lastIndexFor(id) {
      var list = frames();
      for (var i = list.length - 1; i >= 0; i--) {
        for (var j = 0; j < list[i].objects.length; j++) {
          if (list[i].objects[j].id === id) return i;
        }
      }
      return -1;
    }

    function objectAt(id, frame) {
      var list = frames();
      if (!list.length) return null;
      var f = list[clamp(frame, 0, list.length - 1)];
      for (var i = 0; i < f.objects.length; i++) {
        if (f.objects[i].id === id) return f.objects[i];
      }
      return null;
    }

    function latestObject(id) {
      var index = lastIndexFor(id);
      if (index < 0) return null;
      return objectAt(id, index);
    }

    /* The list is deliberately built from the whole session: v0.2 never
       expires a track and never reads the state of the current frame. */
    function listModel() {
      if (!state.session) return [];
      var fps = state.session.meta.fps || 10;
      var rows = state.session.tracks.map(function (track) {
        var last = latestObject(track.id);
        if (!last) return null;
        var lastFrame = lastIndexFor(track.id);
        var dwell = Math.max(0, (lastFrame - track.first) / fps);
        return {
          id: track.id,
          gid: track.gid,
          cls: track.cls,
          color: track.color || "#4da3ff",
          conf: last.conf,
          state: last.state || "active",
          firstFrame: track.first,
          lastFrame: lastFrame,
          dwell: dwell,
          visible: !!objectAt(track.id, state.frame),
          note: track.note || ""
        };
      }).filter(Boolean);

      rows = rows.filter(function (row) {
        if (state.filter.cls !== "all" && row.cls !== state.filter.cls) return false;
        if (state.filter.conf > 0 && (row.conf == null || row.conf < state.filter.conf)) return false;
        if (state.filter.state !== "all" && row.state !== state.filter.state) return false;
        return true;
      });
      return rows;
    }

    function cameraName(id) {
      for (var i = 0; i < state.cameras.length; i++) {
        if (state.cameras[i].id === id) return state.cameras[i].name;
      }
      return id;
    }

    function updatedAgo() {
      if (!state.session) return "--";
      if (state.session.camera && state.session.camera.status === "degraded") {
        var seconds = Math.max(0, Math.round((Date.now() - Date.parse(state.session.lastUpdate)) / 1000));
        return seconds + "s ago";
      }
      return "0.3s ago";
    }

    function cameraStamp() {
      /* v0.2 stamps the wall clock, not the frame time. */
      return new Date().toISOString().slice(11, 19);
    }

    function expectedCameraStamp() {
      if (!state.session) return "--:--:--";
      var t = Date.parse(state.session.startedAt) + (state.frame / state.session.meta.fps) * 1000;
      return new Date(t).toISOString().slice(11, 19);
    }

    function renderCameras() {
      if (!el.cameraList) return;
      el.camCount.textContent = state.cameras.length || 4;
      el.cameraList.replaceChildren();
      if (!state.cameras.length) {
        el.cameraList.appendChild(node("p", "rail-note", "Loading cameras..."));
        return;
      }
      state.cameras.forEach(function (camera) {
        var button = node("button", "cam" + (camera.id === state.cameraId ? " on" : ""));
        button.type = "button";
        button.setAttribute("data-camera", camera.id);
        button.setAttribute("aria-pressed", camera.id === state.cameraId ? "true" : "false");

        var dot = node("span", "status " + (camera.status === "online" ? "" : camera.status));
        var text = node("span");
        text.appendChild(node("span", "cname", camera.name));
        text.appendChild(node("span", "cloc", camera.location));
        var count = node("span", "ccount", String(camera.tracks == null ? 0 : camera.tracks));
        button.appendChild(dot);
        button.appendChild(text);
        button.appendChild(count);
        button.addEventListener("click", function () { loadCamera(camera.id); });
        el.cameraList.appendChild(button);
      });
    }

    function updateHeader() {
      var session = state.session;
      var camera = session && session.camera && !state.loading && !state.error ? session.camera : null;
      if (!camera) {
        for (var i = 0; i < state.cameras.length; i++) {
          if (state.cameras[i].id === state.cameraId) camera = state.cameras[i];
        }
      }
      if (!camera) return;
      el.camName.textContent = camera.name;
      el.camMeta.textContent = camera.location + " \u00b7 " + camera.id;
      el.feedCam.textContent = camera.id;
      el.resBadge.textContent = camera.resolution || "-";
      el.fpsBadge.textContent = (session && session.meta ? session.meta.fps : camera.fps) + " fps";
      el.scenarioNote.textContent = session
        ? session.label + " \u00b7 " + session.tracks.length + " tracks"
        : "Waiting for data";
      el.apiLatency.textContent = session && session.latency != null ? session.latency + " ms" : "-- ms";
      el.updatedAgo.textContent = updatedAgo();
      el.liveBadge.className = "badge live";
      el.liveBadge.innerHTML = "<i></i>LIVE";
    }

    function drawOverlay() {
      if (!state.session || !el.overlay) return;
      var rect = el.player.getBoundingClientRect();
      var width = Math.max(1, Math.round(rect.width));
      var height = Math.max(1, Math.round(rect.height));
      if (el.overlay.width !== width) el.overlay.width = width;
      if (el.overlay.height !== height) el.overlay.height = height;

      var ctx = el.overlay.getContext("2d");
      var started = global.performance ? performance.now() : Date.now();
      var result = global.TrackingOverlay.render(ctx, {
        objects: currentObjects(),
        frameW: state.session.meta.width,
        cssW: width,
        cssH: height,
        selectedId: state.selected
      });
      state.boxes = result.boxes;
      state.labels = result.labels;
      state.drawMs = (global.performance ? performance.now() : Date.now()) - started;
      el.drawMs.textContent = state.drawMs.toFixed(1) + " ms";
    }

    function renderTracks() {
      var rows = listModel();
      var fragment = doc.createDocumentFragment();

      rows.forEach(function (row) {
        var button = node("button", "track" + (row.id === state.selected ? " on" : ""));
        button.type = "button";
        button.setAttribute("data-id", row.id);
        button.setAttribute("aria-pressed", row.id === state.selected ? "true" : "false");

        var bar = node("span", "bar");
        bar.style.background = row.cls === "vehicle" ? "#f5a524" : row.color;
        var main = node("span");
        var id = node("span", "id", row.id);
        id.appendChild(node("em", null, row.gid));
        main.appendChild(id);
        main.appendChild(node("span", "meta", row.cls + " \u00b7 " + row.dwell.toFixed(1) + "s dwell" +
          (row.visible ? "" : " \u00b7 not in frame")));
        var right = node("span", "right");
        right.appendChild(node("span", "conf", row.conf == null ? "--" : Math.round(row.conf * 100) + "%"));
        right.appendChild(node("span", "state " + row.state, row.state));
        right.appendChild(node("span", "dwell", row.visible ? "in view" : "last seen"));
        button.appendChild(bar);
        button.appendChild(main);
        button.appendChild(right);
        fragment.appendChild(button);
      });

      el.trackList.replaceChildren(fragment);
      el.emptyList.hidden = true;   /* v0.2 never shows the empty state */
      el.trackSummary.textContent = rows.length + " tracked \u00b7 " + currentObjects().length + " in view";
      el.inView.textContent = currentObjects().length;
    }

    function renderInspector() {
      if (!state.session) return;
      el.inspector.replaceChildren();
      el.inspector.appendChild(node("div", "inspector-title", "Selected track"));
      var row = null;
      if (state.selected) {
        row = listModel().filter(function (item) { return item.id === state.selected; })[0] || null;
      }
      if (!row) {
        el.inspector.appendChild(node("p", "inspector-empty",
          "Click a track to inspect its box, confidence and dwell time."));
        return;
      }
      var head = node("div", "ihead");
      head.appendChild(node("b", null, row.id));
      head.appendChild(node("span", "state " + row.state, row.state));
      el.inspector.appendChild(head);

      var object = objectAt(row.id, state.frame) || latestObject(row.id);
      var table = node("table");
      var fields = [
        ["Global ID", row.gid],
        ["Class", row.cls],
        ["Confidence", object && object.conf != null ? object.conf.toFixed(2) : "--"],
        ["Box", object ? object.box.map(function (v) { return Math.round(v); }).join(", ") : "--"],
        ["First seen", (row.firstFrame / state.session.meta.fps).toFixed(1) + " s"],
        ["Last seen", (row.lastFrame / state.session.meta.fps).toFixed(1) + " s"],
        ["Dwell", row.dwell.toFixed(1) + " s"],
        ["In frame", row.visible ? "yes" : "no"]
      ];
      fields.forEach(function (pair) {
        var tr = node("tr");
        tr.appendChild(node("td", null, pair[0]));
        tr.appendChild(node("td", null, String(pair[1])));
        table.appendChild(tr);
      });
      el.inspector.appendChild(table);
    }

    function renderEvents() {
      if (!state.session) return;
      var visible = state.session.events.filter(function (event) { return event.frame <= state.frame; });
      visible = visible.slice(-5).reverse();
      el.eventList.replaceChildren();
      el.eventCount.textContent = visible.length + " events";
      if (!visible.length) {
        el.eventList.appendChild(node("p", "inspector-empty", "No events yet."));
        return;
      }
      visible.forEach(function (event) {
        var button = node("button", "event");
        button.type = "button";
        button.appendChild(node("span", "et", clock(event.frame / state.session.meta.fps)));
        button.appendChild(node("span", "ex", event.text));
        button.appendChild(node("span", "ek " + event.type, event.type.replace(/_/g, " ")));
        button.addEventListener("click", function () { seekTo(event.frame, false); });
        el.eventList.appendChild(button);
      });
    }

    function renderControls() {
      el.playBtn.textContent = state.playing ? "Pause" : "Play";
      el.speed.value = String(state.speed);
      el.timeline.max = state.session ? ((frames().length - 1) / state.session.meta.fps).toFixed(1) : "0";
      el.frameMax.textContent = state.session ? String(frames().length - 1) : "0";
    }

    function renderAll() {
      updateHeader();
      renderCameras();
      renderControls();
      drawOverlay();
      renderTracks();
      renderInspector();
      renderEvents();
    }

    function renderFrame() {
      if (!state.session) return;
      var list = frames();
      state.frame = clamp(Math.round(state.frame), 0, list.length - 1);
      var fps = state.session.meta.fps;
      var total = Math.max(0, (list.length - 1) / fps);

      if (player) player.show(state.frame);
      el.timeline.value = String(state.frame / fps);
      el.timecode.textContent = clock(state.frame / fps) + " / " + clock(total);
      el.frameNo.textContent = String(state.frame);
      el.frameMax.textContent = String(list.length - 1);
      el.stamp.textContent = cameraStamp();
      el.updatedAgo.textContent = updatedAgo();
      drawOverlay();
      renderTracks();
      renderInspector();
      renderEvents();
    }

    function seekTo(frame, keepPlaying) {
      if (!state.session) return;
      state.frame = clamp(Math.round(frame), 0, frames().length - 1);
      state.elapsed = state.frame / state.session.meta.fps;
      if (!keepPlaying) {
        state.playing = false;
        renderControls();
      }
      renderFrame();
    }

    function setPlaying(value) {
      state.playing = value;
      lastTick = global.performance ? performance.now() : Date.now();
      renderControls();
    }

    function tick(timestamp) {
      if (state.session && state.playing) {
        if (!lastTick) lastTick = timestamp;
        var dt = (timestamp - lastTick) / 1000;
        lastTick = timestamp;
        state.elapsed += dt * state.speed;
        var total = (frames().length - 1) / state.session.meta.fps;
        if (state.elapsed > total) state.elapsed = total;
        var next = Math.floor(state.elapsed * state.session.meta.fps);
        if (next !== state.frame) {
          state.frame = next;
          renderFrame();
        }
        if (state.elapsed >= total) setPlaying(false);
      } else {
        lastTick = timestamp;
      }
      if (el.wallClock) {
        var now = new Date();
        el.wallClock.textContent = pad(now.getHours(), 2) + ":" + pad(now.getMinutes(), 2) + ":" + pad(now.getSeconds(), 2);
      }
      raf = requestAnimationFrame(tick);
    }

    function showError(error) {
      state.error = error;
      el.errorPanel.hidden = false;
      el.errorCode.textContent = error.code || "ERROR";
      var titles = {
        HTTP_500: "Tracking service returned an error",
        TIMEOUT: "Tracking service timed out",
        NETWORK: "Cannot reach the tracking service",
        STREAM_OFFLINE: "Camera stream is offline",
        MALFORMED: "Tracking data is not in the expected format",
        NOT_FOUND: "Camera was not found"
      };
      el.errorTitle.textContent = titles[error.code] || "Tracking data is unavailable";
      el.errorMsg.textContent = error.message || "Unknown error";
      el.errorDetail.textContent = "at " + (error.at || new Date().toISOString());
    }

    function hideError() {
      el.errorPanel.hidden = true;
    }

    function showBanner(text) {
      el.banner.hidden = false;
      el.banner.textContent = text;
    }

    function hideBanner() {
      el.banner.hidden = true;
      el.banner.textContent = "";
    }

    function setLoading(text) {
      if (text) el.playerStateText.textContent = text;
      el.playerState.hidden = false;
    }

    function loadCamera(id) {
      state.cameraId = id;
      state.loading = true;
      state.error = null;
      hideError();
      hideBanner();
      renderCameras();
      updateHeader();
      setLoading("Loading " + id);

      return api.getSession(id).then(function (session) {
        state.session = session;
        state.frame = 0;
        state.elapsed = 0;
        state.selected = null;
        state.loading = false;
        state.playing = options.autoplay !== false && params.get("paused") !== "1";

        player = global.TrackingPlayer.create({
          img: el.feed,
          frameCount: session.frames.length,
          basePath: options.frameBase || "frames/"
        });
        if (options.preloadFrames !== false) player.preload();
        player.show(0);
        el.playerState.hidden = true;
        hideBanner();
        renderAll();
        lastTick = global.performance ? performance.now() : Date.now();
        return session;
      }).catch(function (error) {
        state.loading = false;
        state.error = error;
        el.playerState.hidden = true;
        if (state.session) {
          showBanner(error.code + ": " + cameraName(id) + " feed unavailable \u00b7 last frame kept");
        } else {
          showError(error);
        }
        return null;
      });
    }

    function loadCameras() {
      setLoading("Loading cameras");
      return api.getCameras().then(function (cameras) {
        state.cameras = cameras;
        el.camCount.textContent = cameras.length;
        renderCameras();
        return loadCamera(state.cameraId);
      }).catch(function (error) {
        state.loading = false;
        el.playerState.hidden = true;
        showError(error);
        renderCameras();
        return null;
      });
    }

    function bind() {
      el.playBtn.addEventListener("click", function () {
        if (!state.session) return;
        if (state.playing) {
          setPlaying(false);
        } else {
          if (state.elapsed >= (frames().length - 1) / state.session.meta.fps) {
            state.elapsed = 0;
            state.frame = 0;
          }
          setPlaying(true);
        }
      });
      el.prevBtn.addEventListener("click", function () { seekTo(state.frame - 1, false); });
      el.nextBtn.addEventListener("click", function () { seekTo(state.frame + 1, false); });
      el.timeline.addEventListener("input", function () {
        seekTo(Math.round(parseFloat(el.timeline.value) * (state.session ? state.session.meta.fps : 10)), false);
      });
      el.speed.addEventListener("change", function () { state.speed = parseFloat(el.speed.value) || 1; });
      el.liveBtn.addEventListener("click", function () {
        if (!state.session) return;
        seekTo(frames().length - 1, false);
      });
      el.clearSel.addEventListener("click", function () {
        state.selected = null;
        renderTracks();
        renderInspector();
        drawOverlay();
      });
      el.classFilter.addEventListener("change", function () {
        state.filter.cls = el.classFilter.value;
        renderTracks();
        renderInspector();
      });
      el.confFilter.addEventListener("input", function () {
        state.filter.conf = parseFloat(el.confFilter.value);
        el.confValue.textContent = Math.round(state.filter.conf * 100) + "%";
        renderTracks();
        renderInspector();
      });
      el.stateFilter.addEventListener("change", function () {
        state.filter.state = el.stateFilter.value;
        renderTracks();
        renderInspector();
      });
      el.trackList.addEventListener("click", function (event) {
        var button = event.target.closest(".track");
        if (!button) return;
        var id = button.getAttribute("data-id");
        state.selected = state.selected === id ? null : id;
        renderTracks();
        renderInspector();
        drawOverlay();
      });

      keyHandler = function (event) {
        var tag = (event.target && event.target.tagName || "").toLowerCase();
        if (tag === "input" || tag === "select" || tag === "textarea") return;
        if (event.code === "Space") {
          event.preventDefault();
          el.playBtn.click();
        } else if (event.code === "ArrowLeft") {
          event.preventDefault();
          seekTo(state.frame - 1, false);
        } else if (event.code === "ArrowRight") {
          event.preventDefault();
          seekTo(state.frame + 1, false);
        }
      };
      doc.addEventListener("keydown", keyHandler);

      resizeHandler = function () { drawOverlay(); };
      global.addEventListener("resize", resizeHandler);
    }

    function destroy() {
      if (raf) cancelAnimationFrame(raf);
      raf = 0;
      if (keyHandler) doc.removeEventListener("keydown", keyHandler);
      if (resizeHandler) global.removeEventListener("resize", resizeHandler);
    }

    bind();
    renderCameras();
    raf = requestAnimationFrame(tick);

    var ready = loadCameras();

    return {
      ready: ready,
      state: function () {
        return {
          cameraId: state.cameraId,
          frame: state.frame,
          frameCount: frames().length,
          fps: state.session ? state.session.meta.fps : 0,
          playing: state.playing,
          speed: state.speed,
          filter: { cls: state.filter.cls, conf: state.filter.conf, state: state.filter.state },
          selected: state.selected,
          scenario: state.session ? state.session.scenario : null,
          lastUpdate: state.session ? state.session.lastUpdate : null,
          camera: state.session ? state.session.camera : null,
          error: state.error ? state.error.code : null,
          loading: state.loading
        };
      },
      session: function () { return state.session; },
      cameras: function () { return state.cameras; },
      trackRows: listModel,
      objects: currentObjects,
      overlayBoxes: function () { return state.boxes; },
      labels: function () { return state.labels; },
      drawMs: function () { return state.drawMs; },
      expectedCameraStamp: expectedCameraStamp,
      loadCamera: loadCamera,
      setFrame: function (frame) { seekTo(frame, false); },
      seekTo: seekTo,
      render: renderFrame,
      resize: drawOverlay,
      play: function () { setPlaying(true); },
      pause: function () { setPlaying(false); },
      select: function (id) { state.selected = id; renderTracks(); renderInspector(); drawOverlay(); },
      setFilter: function (patch) {
        if (patch.cls != null) {
          state.filter.cls = patch.cls;
          el.classFilter.value = patch.cls;
        }
        if (patch.conf != null) {
          state.filter.conf = patch.conf;
          el.confFilter.value = String(patch.conf);
          el.confValue.textContent = Math.round(patch.conf * 100) + "%";
        }
        if (patch.state != null) {
          state.filter.state = patch.state;
          el.stateFilter.value = patch.state;
        }
        renderTracks();
        renderInspector();
      },
      api: api,
      destroy: destroy
    };
  }

  global.TrackingApp = { create: create };

  if (doc && $("#app") && !global.__MANUAL_APP__) {
    doc.addEventListener("DOMContentLoaded", function () {
      var params = new URLSearchParams(global.location.search);
      var instance = create({
        cameraId: params.get("camera") || "CAM-01",
        scenario: params.get("scenario") || "baseline",
        autoplay: params.get("paused") !== "1"
      });
      global.__APP__ = instance;
      var startFrame = parseInt(params.get("frame"), 10);
      if (!isNaN(startFrame)) {
        instance.ready.then(function () { instance.setFrame(startFrame); });
      }
      var selectId = params.get("select");
      if (selectId) {
        instance.ready.then(function () { instance.select(selectId); });
      }
    });
  }
})(window);
