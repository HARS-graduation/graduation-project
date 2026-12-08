/* Fight alert API adapter.
   HTTP mode talks to the existing alerts API and upgrades to the planned
   /api/v1/ws/alerts push channel when the backend exposes it. If push is not
   available the adapter falls back to polling and tells the UI why. */
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory(require("./fight-model.js"));
  } else {
    root.FightApi = factory(root.FightModel);
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function (model) {
  "use strict";

  var root = typeof globalThis !== "undefined" ? globalThis : this;

  function ApiError(kind, message, options) {
    options = options || {};
    this.name = "ApiError";
    this.kind = kind;
    this.code = options.code || kind;
    this.message = message;
    this.status = options.status || 0;
    this.details = options.details || null;
    this.retryable = !!options.retryable;
    this.at = new Date().toISOString();
  }
  ApiError.prototype = Object.create(Error.prototype);
  ApiError.prototype.constructor = ApiError;

  function deriveWsUrl(baseUrl) {
    if (!baseUrl) return null;
    try {
      var url = new URL(baseUrl, root.location ? root.location.href : "http://localhost");
      url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
      url.pathname = "/api/v1/ws/alerts";
      url.search = "";
      url.hash = "";
      return url.toString();
    } catch (error) {
      return null;
    }
  }

  function buildListQuery(options) {
    options = options || {};
    var params = new URLSearchParams();
    params.set("event_type", "fight");
    params.set("limit", String(options.limit == null ? 100 : options.limit));
    if (options.offset) params.set("offset", String(options.offset));
    if (options.sensitivity != null) {
      params.set("min_confidence", String(model.thresholdFor(options.sensitivity)));
    }
    if (options.cameraId && options.cameraId !== "all") {
      params.set("camera_id", options.cameraId);
    }
    if (options.status && options.status !== "all") {
      params.set("status", options.status);
    }
    if (options.since) params.set("from", options.since);
    return params.toString();
  }

  function createHttpApi(options) {
    options = options || {};
    var baseUrl = (options.baseUrl || "").replace(/\/$/, "");
    var fetchImpl =
      options.fetchImpl ||
      (root.fetch ? root.fetch.bind(root) : null);
    var WebSocketImpl =
      options.WebSocketImpl === undefined ? root.WebSocket : options.WebSocketImpl;
    var timeoutMs = options.timeoutMs == null ? 4000 : options.timeoutMs;
    var pollMs = options.pollMs == null ? 3000 : options.pollMs;
    var maxPollMs = options.maxPollMs == null ? 30000 : options.maxPollMs;
    var retries = options.retries == null ? 1 : options.retries;
    var actor = options.actor || "operator";
    var wsUrl =
      options.wsUrl === undefined ? deriveWsUrl(baseUrl) : options.wsUrl;
    var timers = options.timers || {
      setTimeout: root.setTimeout.bind(root),
      clearTimeout: root.clearTimeout.bind(root),
      setInterval: root.setInterval.bind(root),
      clearInterval: root.clearInterval.bind(root)
    };

    function sleep(ms) {
      return new Promise(function (resolve) {
        timers.setTimeout(resolve, ms);
      });
    }

    function request(path, requestOptions) {
      if (!fetchImpl) {
        return Promise.reject(
          new ApiError("network", "fetch is not available in this browser.", {
            retryable: false
          })
        );
      }
      var controller = new AbortController();
      var timer = timers.setTimeout(function () {
        controller.abort();
      }, timeoutMs);
      var headers = { Accept: "application/json" };
      if (requestOptions && requestOptions.body) {
        headers["Content-Type"] = "application/json";
      }
      if (requestOptions && requestOptions.userId) {
        headers["X-User-Id"] = requestOptions.userId;
      }
      return fetchImpl(baseUrl + path, {
        method: (requestOptions && requestOptions.method) || "GET",
        headers: headers,
        body: requestOptions && requestOptions.body,
        signal: controller.signal
      })
        .then(
          function (response) {
            timers.clearTimeout(timer);
            return response
              .json()
              .catch(function () {
                return null;
              })
              .then(function (body) {
                if (!response.ok) {
                  var detail = body && body.error ? body.error : {};
                  throw new ApiError(
                    "http",
                    detail.message || "The alerts API returned " + response.status + ".",
                    {
                      status: response.status,
                      code: detail.code || "http_" + response.status,
                      details: detail.details || null,
                      retryable: response.status >= 500 || response.status === 429
                    }
                  );
                }
                if (body == null) {
                  throw new model.ContractError(
                    "empty_body",
                    "The alerts API returned an empty or non-JSON body."
                  );
                }
                return body;
              });
          },
          function (error) {
            timers.clearTimeout(timer);
            if (error && error.name === "AbortError") {
              throw new ApiError(
                "timeout",
                "The alerts API did not reply within " + timeoutMs + " ms.",
                { retryable: true }
              );
            }
            throw new ApiError(
              "network",
              "Cannot reach the alerts API. Check that the backend is running.",
              { retryable: true }
            );
          }
        );
    }

    function withRetry(run) {
      var attempt = 0;
      function again() {
        return run().catch(function (error) {
          if (!error.retryable || attempt >= retries) throw error;
          attempt += 1;
          return sleep(180 * attempt).then(again);
        });
      }
      return again();
    }

    function listAlerts(options) {
      options = options || {};
      var started = Date.now();
      return withRetry(function () {
        return request("/api/v1/alerts?" + buildListQuery(options));
      }).then(function (body) {
        var page = model.normalisePage(body);
        page.latencyMs = Date.now() - started;
        return page;
      });
    }

    function listCameras() {
      return request("/api/v1/cameras").then(function (body) {
        if (!Array.isArray(body)) {
          throw new model.ContractError(
            "bad_cameras",
            "The cameras API did not return a list."
          );
        }
        return body
          .filter(function (camera) {
            return camera && camera.camera_id;
          })
          .map(function (camera) {
            return {
              camera_id: String(camera.camera_id),
              name: camera.name || String(camera.camera_id),
              zone: camera.zone || "",
              status: camera.status || "unknown"
            };
          });
      });
    }

    function getAlert(eventId) {
      return request("/api/v1/alerts/" + encodeURIComponent(eventId)).then(
        function (body) {
          return model.normaliseAlert(body);
        }
      );
    }

    function decide(eventId, status) {
      if (status !== "confirmed" && status !== "dismissed") {
        return Promise.reject(
          new ApiError("bad_decision", "Decision must be confirmed or dismissed.", {
            retryable: false
          })
        );
      }
      return request("/api/v1/alerts/" + encodeURIComponent(eventId) + "/status", {
        method: "PATCH",
        body: JSON.stringify({ status: status }),
        userId: actor
      }).then(function (body) {
        return model.normaliseAlert(body);
      });
    }

    function connectLive(handlers) {
      handlers = handlers || {};
      var stopped = false;
      var socket = null;
      var mode = "connecting";
      var pollTimer = null;
      var openTimer = null;
      var heartbeat = null;
      var delay = pollMs;
      var lastSuccessAt = null;

      function emitStatus(extra) {
        if (handlers.onStatus) {
          handlers.onStatus(
            Object.assign(
              {
                channel: mode,
                wsUrl: wsUrl,
                lastSuccessAt: lastSuccessAt,
                pollMs: pollMs
              },
              extra || {}
            )
          );
        }
      }

      function schedule(delayMs) {
        if (stopped) return;
        pollTimer = timers.setTimeout(function () {
          pollTimer = null;
          pollOnce();
        }, delayMs);
      }

      function pollOnce() {
        if (stopped) return Promise.resolve(null);
        return listAlerts({ limit: 100, offset: 0 })
          .then(function (page) {
            lastSuccessAt = new Date().toISOString();
            delay = pollMs;
            if (handlers.onPage) handlers.onPage(page);
            emitStatus({ detail: "poll_ok" });
            schedule(pollMs);
            return page;
          })
          .catch(function (error) {
            if (stopped) return null;
            if (handlers.onError) handlers.onError(error);
            delay = Math.min(maxPollMs, Math.max(pollMs, delay * 2));
            emitStatus({ detail: "poll_error", error: error });
            schedule(delay);
            return null;
          });
      }

      function startPolling(reason) {
        if (stopped) return;
        if (mode === "polling" && pollTimer) return;
        closeSocket();
        mode = "polling";
        emitStatus({ detail: reason || "polling" });
        pollOnce();
      }

      function closeSocket() {
        if (openTimer) {
          timers.clearTimeout(openTimer);
          openTimer = null;
        }
        if (heartbeat) {
          timers.clearInterval(heartbeat);
          heartbeat = null;
        }
        if (socket) {
          var current = socket;
          socket = null;
          try {
            current.onopen = current.onmessage = current.onerror = current.onclose = null;
            current.close();
          } catch (error) {
            /* already closed */
          }
        }
      }

      function startWebSocket() {
        if (stopped) return;
        if (!wsUrl || !WebSocketImpl) {
          startPolling("push_unsupported");
          return;
        }
        mode = "connecting";
        emitStatus({ detail: "connecting" });
        try {
          socket = new WebSocketImpl(wsUrl);
        } catch (error) {
          startPolling("push_unavailable");
          return;
        }
        openTimer = timers.setTimeout(function () {
          openTimer = null;
          if (mode !== "live") startPolling("push_timeout");
        }, 2500);

        socket.onopen = function () {
          if (stopped) return;
          if (openTimer) {
            timers.clearTimeout(openTimer);
            openTimer = null;
          }
          mode = "live";
          lastSuccessAt = new Date().toISOString();
          emitStatus({ detail: "push_ok" });
          heartbeat = timers.setInterval(function () {
            if (socket && socket.readyState === 1) {
              try {
                socket.send(JSON.stringify({ type: "ping" }));
              } catch (error) {
                /* ignore heartbeat errors */
              }
            }
          }, 25000);
        };

        socket.onmessage = function (event) {
          if (stopped) return;
          var payload;
          try {
            payload = JSON.parse(event.data);
          } catch (error) {
            if (handlers.onError) {
              handlers.onError(
                new model.ContractError(
                  "bad_push_json",
                  "Live push payload is not valid JSON."
                )
              );
            }
            return;
          }
          if (!payload || payload.type === "ping" || payload.type === "pong") return;
          var raw = payload.type === "alert" ? payload.alert : payload;
          try {
            var alert = model.normaliseAlert(raw);
            if (handlers.onEvent) handlers.onEvent(alert);
          } catch (error) {
            if (handlers.onError) handlers.onError(error);
          }
        };

        socket.onerror = function () {
          if (stopped) return;
          if (mode !== "live") startPolling("push_unavailable");
        };

        socket.onclose = function () {
          if (stopped) return;
          startPolling(mode === "live" ? "push_closed" : "push_unavailable");
        };
      }

      startWebSocket();

      return {
        stop: function () {
          stopped = true;
          if (pollTimer) {
            timers.clearTimeout(pollTimer);
            pollTimer = null;
          }
          closeSocket();
        },
        pollNow: pollOnce,
        getMode: function () {
          return mode;
        }
      };
    }

    return {
      mode: "http",
      baseUrl: baseUrl,
      wsUrl: wsUrl,
      listAlerts: listAlerts,
      listCameras: listCameras,
      getAlert: getAlert,
      decide: decide,
      connectLive: connectLive
    };
  }

  return {
    ApiError: ApiError,
    createHttpApi: createHttpApi,
    deriveWsUrl: deriveWsUrl,
    buildListQuery: buildListQuery
  };
});
