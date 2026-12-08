"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const API = require("../../../frontend/fight-alert-console/assets/fight-api.js");

const ALERT = {
  event_id: "EVT-1",
  event_type: "fight",
  camera_id: "CAM-002",
  timestamp: "2026-12-08T10:15:02.000Z",
  confidence: 0.93,
  status: "new",
  track_id: "T-201",
  reason: "two persons"
};

function response(status, body) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body
  };
}

function pageBody(items) {
  return { items: items || [ALERT], total: (items || [ALERT]).length, limit: 100, offset: 0 };
}

test("buildListQuery carries fight filters without inventing params", () => {
  const q = new URLSearchParams(
    API.buildListQuery({
      limit: 25,
      offset: 50,
      sensitivity: 50,
      cameraId: "CAM-002",
      status: "new",
      since: "2026-12-08T00:00:00.000Z"
    })
  );
  assert.equal(q.get("event_type"), "fight");
  assert.equal(q.get("limit"), "25");
  assert.equal(q.get("offset"), "50");
  assert.equal(q.get("min_confidence"), "0.65");
  assert.equal(q.get("camera_id"), "CAM-002");
  assert.equal(q.get("status"), "new");
  assert.equal(q.get("from"), "2026-12-08T00:00:00.000Z");
});

test("deriveWsUrl points at the planned alerts push endpoint", () => {
  assert.equal(
    API.deriveWsUrl("http://127.0.0.1:8000"),
    "ws://127.0.0.1:8000/api/v1/ws/alerts"
  );
  assert.equal(
    API.deriveWsUrl("https://alerts.example.com/base"),
    "wss://alerts.example.com/api/v1/ws/alerts"
  );
  assert.equal(API.deriveWsUrl(""), null);
});

test("listAlerts normalises the page and reports latency", async () => {
  const api = API.createHttpApi({
    baseUrl: "http://test",
    fetchImpl: async () => response(200, pageBody())
  });
  const result = await api.listAlerts({ limit: 100 });
  assert.equal(result.items.length, 1);
  assert.equal(result.items[0].track_ids[0], "T-201");
  assert.equal(result.total, 1);
  assert.equal(typeof result.latencyMs, "number");
});

test("listAlerts retries a 500 and then surfaces the API error", async () => {
  let calls = 0;
  const api = API.createHttpApi({
    baseUrl: "http://test",
    retries: 1,
    fetchImpl: async () => {
      calls += 1;
      return response(500, { error: { code: "internal_error", message: "boom" } });
    }
  });
  await assert.rejects(
    () => api.listAlerts(),
    (error) => error.name === "ApiError" && error.status === 500 && error.retryable
  );
  assert.equal(calls, 2);
});

test("listAlerts reports a timeout as a retryable error", async () => {
  let calls = 0;
  const api = API.createHttpApi({
    baseUrl: "http://test",
    retries: 0,
    timeoutMs: 15,
    fetchImpl: (url, options) => {
      calls += 1;
      return new Promise((resolve, reject) => {
        options.signal.addEventListener("abort", () => {
          const error = new Error("aborted");
          error.name = "AbortError";
          reject(error);
        });
      });
    }
  });
  await assert.rejects(
    () => api.listAlerts(),
    (error) => error.kind === "timeout" && error.retryable
  );
  assert.equal(calls, 1);
});

test("listAlerts rejects an empty or non-JSON body as a contract error", async () => {
  const api = API.createHttpApi({
    baseUrl: "http://test",
    fetchImpl: async () => ({
      ok: true,
      status: 200,
      json: async () => {
        throw new Error("not json");
      }
    })
  });
  await assert.rejects(
    () => api.listAlerts(),
    (error) => error.name === "ContractError" && error.code === "empty_body"
  );
});

test("decide sends the operator header and surfaces a 409", async () => {
  let seen = null;
  const api = API.createHttpApi({
    baseUrl: "http://test",
    actor: "M. Ezzat",
    fetchImpl: async (url, options) => {
      seen = { url, options };
      return response(409, {
        error: {
          code: "invalid_status_transition",
          message: "Alert is already confirmed"
        }
      });
    }
  });
  await assert.rejects(
    () => api.decide("EVT-1", "dismissed"),
    (error) =>
      error.status === 409 && error.code === "invalid_status_transition"
  );
  assert.match(seen.url, /\/api\/v1\/alerts\/EVT-1\/status$/);
  assert.equal(seen.options.method, "PATCH");
  assert.equal(seen.options.headers["X-User-Id"], "M. Ezzat");
  assert.deepEqual(JSON.parse(seen.options.body), { status: "dismissed" });
});

class FakeSocket {
  constructor(url) {
    this.url = url;
    this.readyState = 0;
    FakeSocket.instances.push(this);
    setTimeout(() => {
      if (FakeSocket.fail) {
        this.readyState = 3;
        if (this.onerror) this.onerror();
        if (this.onclose) this.onclose();
      } else {
        this.readyState = 1;
        if (this.onopen) this.onopen();
      }
    }, 5);
  }
  send() {}
  close() {
    this.readyState = 3;
  }
  emit(payload) {
    if (this.onmessage) this.onmessage({ data: JSON.stringify(payload) });
  }
}
FakeSocket.instances = [];

test("connectLive uses push when available", async () => {
  FakeSocket.instances = [];
  FakeSocket.fail = false;
  const statuses = [];
  const events = [];
  const api = API.createHttpApi({
    baseUrl: "http://test",
    fetchImpl: async () => response(200, pageBody()),
    WebSocketImpl: FakeSocket,
    pollMs: 20
  });
  const live = api.connectLive({
    onStatus: (status) => statuses.push(status),
    onEvent: (alert) => events.push(alert)
  });
  await new Promise((resolve) => setTimeout(resolve, 25));
  const socket = FakeSocket.instances[0];
  assert.ok(socket.url.endsWith("/api/v1/ws/alerts"));
  socket.emit({ type: "alert", alert: ALERT });
  assert.equal(events.length, 1);
  assert.equal(events[0].event_id, "EVT-1");
  assert.equal(statuses[statuses.length - 1].channel, "live");
  live.stop();
});

test("connectLive falls back to polling when push is unavailable", async () => {
  FakeSocket.instances = [];
  FakeSocket.fail = true;
  let pages = 0;
  const statuses = [];
  const api = API.createHttpApi({
    baseUrl: "http://test",
    retries: 0,
    pollMs: 20,
    fetchImpl: async () => {
      pages += 1;
      return response(200, pageBody());
    },
    WebSocketImpl: FakeSocket
  });
  const live = api.connectLive({
    onStatus: (status) => statuses.push(status),
    onPage: () => {}
  });
  await new Promise((resolve) => setTimeout(resolve, 90));
  assert.ok(pages >= 1);
  assert.equal(live.getMode(), "polling");
  assert.ok(statuses.some((status) => status.channel === "polling"));
  live.stop();
});

test("connectLive polls when the browser has no WebSocket", async () => {
  let pages = 0;
  const statuses = [];
  const api = API.createHttpApi({
    baseUrl: "http://test",
    fetchImpl: async () => {
      pages += 1;
      return response(200, pageBody());
    },
    WebSocketImpl: null,
    pollMs: 20
  });
  const live = api.connectLive({
    onStatus: (status) => statuses.push(status),
    onPage: () => {}
  });
  await new Promise((resolve) => setTimeout(resolve, 40));
  assert.ok(pages >= 1);
  assert.ok(statuses.some((status) => status.channel === "polling"));
  live.stop();
});
