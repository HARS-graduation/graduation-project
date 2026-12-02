/* Tracking API adapter.
   Mock mode serves the generated scenarios; HTTP mode is the contract the real
   backend has to implement. Both return the same session shape. */

(function (global) {
  "use strict";

  var CAMERAS = [
    { id: "CAM-01", name: "Main Corridor", location: "Block A - Level 1",
      status: "online", fps: 10, resolution: "960x540", tracks: 3, protocol: "WebRTC (mock frames)" },
    { id: "CAM-02", name: "Main Gate", location: "Block A - Entrance",
      status: "online", fps: 10, resolution: "960x540", tracks: 0, protocol: "WebRTC (mock frames)" },
    { id: "CAM-03", name: "Lab Block", location: "Block B - Level 2",
      status: "offline", fps: 0, resolution: "-", tracks: 0, protocol: "RTSP" },
    { id: "CAM-04", name: "Parking", location: "Block C - Basement",
      status: "degraded", fps: 8, resolution: "960x540", tracks: 3, protocol: "HLS" }
  ];

  function ApiError(code, message, options) {
    this.name = "ApiError";
    this.code = code;
    this.message = message;
    this.status = options && options.status ? options.status : 0;
    this.retryable = !!(options && options.retryable);
    this.at = new Date().toISOString();
  }
  ApiError.prototype = Object.create(Error.prototype);
  ApiError.prototype.constructor = ApiError;

  function sleep(ms) {
    return new Promise(function (resolve) { setTimeout(resolve, ms); });
  }

  function clone(value) {
    return JSON.parse(JSON.stringify(value));
  }

  function create(options) {
    options = options || {};
    var mode = options.mode || "mock";
    var baseUrl = options.baseUrl || "";
    var latency = options.latency == null ? 90 : options.latency;
    var timeout = options.timeout == null ? 1200 : options.timeout;
    var retries = options.retries == null ? 1 : options.retries;
    var fetchImpl = options.fetchImpl || (global.fetch ? global.fetch.bind(global) : null);
    var query = new URLSearchParams(global.location ? global.location.search : "");
    var fail = options.fail || query.get("fail") || "";
    var scenario = options.scenario || query.get("scenario") || "baseline";

    function request(path, accept) {
      if (!fetchImpl) {
        return Promise.reject(new ApiError("NETWORK", "fetch is not available", { retryable: false }));
      }
      var controller = new AbortController();
      var timer = setTimeout(function () { controller.abort(); }, timeout);
      return fetchImpl(baseUrl + path, {
        signal: controller.signal,
        headers: { Accept: "application/json" }
      }).then(function (response) {
        clearTimeout(timer);
        if (!response.ok) {
          throw new ApiError("HTTP_" + response.status,
            "Request failed with " + response.status,
            { status: response.status, retryable: response.status >= 500 });
        }
        return response.json().catch(function () {
          throw new ApiError("MALFORMED", "Response is not valid JSON", { retryable: false });
        });
      }).catch(function (error) {
        clearTimeout(timer);
        if (error instanceof ApiError) throw error;
        if (error && error.name === "AbortError") {
          throw new ApiError("TIMEOUT", "The API did not reply within " + timeout + " ms",
            { retryable: true });
        }
        throw new ApiError("NETWORK", "Network error while calling the API", { retryable: true });
      }).then(function (body) {
        if (accept && !accept(body)) {
          throw new ApiError("MALFORMED", "Response does not match the tracking contract",
            { retryable: false });
        }
        return body;
      });
    }

    function withRetry(run) {
      var attempt = 0;
      function again() {
        return run().catch(function (error) {
          if (!error.retryable || attempt >= retries) throw error;
          attempt += 1;
          return sleep(80 * attempt).then(again);
        });
      }
      return again();
    }

    function isValidCameras(body) {
      return Array.isArray(body) && body.every(function (camera) {
        return camera && typeof camera.id === "string" && typeof camera.status === "string";
      });
    }

    function isValidSession(body) {
      return body && cameraShape(body.camera) &&
        Array.isArray(body.frames) && body.frames.length > 0 &&
        body.frames.every(function (frame) {
          return frame && Array.isArray(frame.objects);
        });
    }

    function cameraShape(camera) {
      return camera && typeof camera.id === "string" && typeof camera.name === "string";
    }

    function getCameras() {
      if (mode === "http") {
        return withRetry(function () {
          return request("/api/cameras", isValidCameras);
        });
      }
      return sleep(latency).then(function () {
        if (fail === "api") {
          throw new ApiError("HTTP_500", "Camera list failed with 500", { status: 500, retryable: true });
        }
        return clone(CAMERAS);
      });
    }

    function cameraById(id) {
      for (var i = 0; i < CAMERAS.length; i++) {
        if (CAMERAS[i].id === id) return CAMERAS[i];
      }
      return null;
    }

    function mockSession(cameraId) {
      var camera = cameraById(cameraId);
      if (!camera) {
        throw new ApiError("NOT_FOUND", "Unknown camera " + cameraId, { status: 404 });
      }
      if (camera.status === "offline") {
        throw new ApiError("STREAM_OFFLINE", camera.name + " is offline", { retryable: true });
      }
      var name = cameraId === "CAM-02" ? "empty" : scenario;
      var data = global.TrackingScenarios.build(name);
      data.camera = clone(camera);
      data.camera.status = camera.status;
      var lag = cameraId === "CAM-04" ? 12400 : 340;
      data.lastUpdate = new Date(Date.now() - lag).toISOString();
      data.staleAfterMs = 4000;
      data.scenario = name;
      data.latency = Math.round(latency + 12);
      return data;
    }

    function getSession(cameraId) {
      var started = Date.now();
      if (mode === "http") {
        return withRetry(function () {
          return request("/api/cameras/" + encodeURIComponent(cameraId) + "/session?window=12",
            isValidSession);
        }).then(function (body) {
          body.latency = Date.now() - started;
          return body;
        });
      }
      return sleep(fail === "timeout" ? timeout + 250 : latency).then(function () {
        if (fail === "timeout") {
          throw new ApiError("TIMEOUT", "The session did not reply within " + timeout + " ms",
            { retryable: true });
        }
        if (fail === "session" && cameraId === "CAM-01") {
          throw new ApiError("HTTP_500", "Session failed with 500", { status: 500, retryable: true });
        }
        if (fail === "malformed" && cameraId === "CAM-01") {
          throw new ApiError("MALFORMED", "frames is not an array", { retryable: false });
        }
        return mockSession(cameraId);
      });
    }

    return {
      mode: mode,
      getCameras: getCameras,
      getSession: getSession,
      cameraById: cameraById
    };
  }

  global.TrackingAPI = { create: create, ApiError: ApiError, cameras: CAMERAS };
})(window);
