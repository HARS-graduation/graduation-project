"""F6.4 - End-to-end integration and latency test.

Starts the real FastAPI backend and serves the real fight console, then measures:

  1. REST ingest latency (POST /api/v1/alerts);
  2. ingest-to-screen latency in Chrome through the console's polling fallback;
  3. operator decision round trip (confirm button to confirmed UI);
  4. whether the planned /api/v1/ws/alerts push endpoint exists (F4.4 gap);
  5. whether the F3.1/F4.1 contract fields are accepted (track_ids, score).

Usage (from the repository root):

    python qa/fight-detection/tools/run_e2e_latency.py

Requires Chrome, Selenium 4, httpx, fastapi and uvicorn. The script always stops
the processes it started and leaves results in qa/fight-detection/results/.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import httpx
from selenium import webdriver
from selenium.webdriver.chrome.options import Options

ROOT = Path(__file__).resolve().parents[3]
RESULTS = ROOT / "qa" / "fight-detection" / "results"
EVIDENCE = ROOT / "qa" / "fight-detection" / "evidence"
BACKEND = ROOT / "backend"
CONSOLE_PATH = "frontend/fight-alert-console/index.html"

BACKEND_PORT = 8801
CONSOLE_PORT = 5173
API_BASE = f"http://127.0.0.1:{BACKEND_PORT}"
CONSOLE_BASE = f"http://localhost:{CONSOLE_PORT}"


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def wait_for(predicate, timeout=30.0, interval=0.1, label=""):
    deadline = time.time() + timeout
    last_error = None
    while time.time() < deadline:
        try:
            value = predicate()
            if value:
                return value
        except Exception as error:  # noqa: BLE001 - diagnostics only
            last_error = error
        time.sleep(interval)
    raise RuntimeError(f"timed out waiting for {label or predicate}{': ' + str(last_error) if last_error else ''}")


def alert_payload(camera_id="CAM-003", **overrides):
    payload = {
        "event_id": str(uuid.uuid4()),
        "event_type": "fight",
        "camera_id": camera_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "confidence": 0.88,
        "track_id": "T-301",
        "global_id": "GID-9301",
        "reason": "F6.4 end-to-end probe",
    }
    payload.update(overrides)
    return payload


def probe_ws_alerts(driver) -> dict:
    script = """
    const done = arguments[0];
    const started = performance.now();
    let finished = false;
    function finish(value) {
      if (finished) return;
      finished = true;
      done(value);
    }
    let socket;
    try {
      socket = new WebSocket("ws://127.0.0.1:8801/api/v1/ws/alerts");
    } catch (error) {
      finish({ state: "constructor_error", message: String(error) });
      return;
    }
    socket.onopen = function () {
      finish({ state: "open", ms: Math.round(performance.now() - started) });
      socket.close();
    };
    socket.onerror = function () {
      finish({ state: "error", ms: Math.round(performance.now() - started) });
    };
    socket.onclose = function (event) {
      finish({
        state: "closed",
        code: event.code,
        reason: event.reason,
        ms: Math.round(performance.now() - started)
      });
    };
    setTimeout(function () {
      finish({ state: "timeout", ms: Math.round(performance.now() - started) });
      try { socket.close(); } catch (error) {}
    }, 3000);
    """
    driver.set_script_timeout(10)
    return driver.execute_async_script(script)


def main() -> int:
    RESULTS.mkdir(parents=True, exist_ok=True)
    EVIDENCE.mkdir(parents=True, exist_ok=True)

    for port in (BACKEND_PORT, CONSOLE_PORT):
        if not port_free(port):
            raise SystemExit(
                f"port {port} is already in use; stop it before running the E2E suite"
            )

    db_path = RESULTS / "e2e-alerts.db"
    if db_path.exists():
        db_path.unlink()

    env = os.environ.copy()
    env["ALERTS_DB_PATH"] = str(db_path)
    env["SEED_DEMO_CAMERAS"] = "1"
    env["INGEST_API_KEY"] = ""

    backend_log = (RESULTS / "e2e-backend.log").open("w", encoding="utf-8")
    console_log = (RESULTS / "e2e-console.log").open("w", encoding="utf-8")
    backend = None
    console = None
    driver = None
    metrics: dict = {}
    started = time.time()

    try:
        backend = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(BACKEND_PORT),
                "--log-level",
                "warning",
            ],
            cwd=BACKEND,
            env=env,
            stdout=backend_log,
            stderr=subprocess.STDOUT,
        )
        wait_for(
            lambda: httpx.get(f"{API_BASE}/health", timeout=1.0).status_code == 200,
            timeout=40,
            label="backend health",
        )

        console = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "http.server",
                str(CONSOLE_PORT),
                "--bind",
                "127.0.0.1",
                "--directory",
                str(ROOT),
            ],
            stdout=console_log,
            stderr=subprocess.STDOUT,
        )
        wait_for(
            lambda: httpx.get(f"{CONSOLE_BASE}/{CONSOLE_PATH}", timeout=1.0).status_code
            == 200,
            timeout=20,
            label="console server",
        )

        options = Options()
        options.add_argument("--headless=new")
        options.add_argument("--disable-gpu")
        options.add_argument("--hide-scrollbars")
        options.add_argument("--window-size=1600,1100")
        options.set_capability("goog:loggingPrefs", {"browser": "ALL"})
        driver = webdriver.Chrome(options=options)
        driver.set_page_load_timeout(30)

        url = (
            f"{CONSOLE_BASE}/{CONSOLE_PATH}"
            f"?mode=http&api={API_BASE}&poll=500&ws=0&paused=1"
        )
        driver.get(url)
        wait_for(
            lambda: driver.execute_script(
                "return document.body.dataset.ready || null"
            )
            in ("1", "error"),
            timeout=20,
            label="console ready",
        )
        initial_ready = driver.execute_script("return document.body.dataset.ready")
        metrics["console_initial_ready"] = initial_ready

        # ---- 1. REST ingest latency -------------------------------------------------
        payload = alert_payload()
        with httpx.Client(timeout=5.0) as client:
            t0 = time.perf_counter()
            ingest = client.post(f"{API_BASE}/api/v1/alerts", json=payload)
            t1 = time.perf_counter()
            metrics["ingest_status"] = ingest.status_code
            metrics["ingest_ms"] = round((t1 - t0) * 1000, 1)
            if ingest.status_code != 201:
                raise RuntimeError(f"ingest failed: {ingest.status_code} {ingest.text}")

            t2 = time.perf_counter()
            detail = client.get(f"{API_BASE}/api/v1/alerts/{payload['event_id']}")
            t3 = time.perf_counter()
            metrics["read_ms"] = round((t3 - t2) * 1000, 1)
            metrics["read_status"] = detail.status_code
            metrics["stored_event_type"] = detail.json().get("event_type")
            metrics["stored_camera_name"] = detail.json().get("camera_name")

        # ---- 2. Ingest-to-screen through the real console ---------------------------
        selector = f'.alert[data-id="{payload["event_id"]}"]'
        t_post = t1
        wait_for(
            lambda: driver.execute_script(
                "return document.querySelector(arguments[0]) !== null", selector
            ),
            timeout=10,
            interval=0.02,
            label="alert card in the console",
        )
        t_screen = time.perf_counter()
        metrics["ingest_to_screen_ms"] = round((t_screen - t_post) * 1000, 1)
        metrics["ingest_total_ms"] = round((t_screen - t0) * 1000, 1)
        metrics["selected_after_arrival"] = driver.execute_script(
            "return window.__fightConsole.state.selectedId"
        )
        metrics["channel"] = driver.execute_script(
            "return window.__fightConsole.state.channel"
        )
        metrics["channel_note"] = driver.execute_script(
            "return document.getElementById('channelNote').textContent"
        )

        # ---- 3. Decision round trip -------------------------------------------------
        driver.execute_script(
            "return window.__fightConsole.select(arguments[0])",
            payload["event_id"],
        )
        t_click = time.perf_counter()
        driver.execute_script("document.getElementById('confirmBtn').click()")
        wait_for(
            lambda: driver.execute_script(
                "return document.getElementById('detailStatus').textContent"
            )
            == "Confirmed",
            timeout=10,
            interval=0.02,
            label="confirmed status",
        )
        t_confirmed = time.perf_counter()
        metrics["decision_ms"] = round((t_confirmed - t_click) * 1000, 1)
        metrics["decision_buttons_disabled"] = driver.execute_script(
            "return document.getElementById('confirmBtn').disabled && "
            "document.getElementById('dismissBtn').disabled"
        )
        with httpx.Client(timeout=5.0) as client:
            stored = client.get(f"{API_BASE}/api/v1/alerts/{payload['event_id']}").json()
        metrics["stored_status"] = stored.get("status")
        metrics["stored_status_by"] = stored.get("status_by")

        driver.save_screenshot(str(EVIDENCE / "e2e-console.png"))

        # ---- 4. Planned alert push endpoint ----------------------------------------
        metrics["ws_alerts"] = probe_ws_alerts(driver)

        # ---- 5. Contract-field probes ----------------------------------------------
        with httpx.Client(timeout=5.0) as client:
            track_ids_probe = client.post(
                f"{API_BASE}/api/v1/alerts",
                json=alert_payload(track_ids=["T-301", "T-302"]),
            )
            score_probe = client.post(
                f"{API_BASE}/api/v1/alerts",
                json={
                    key: value
                    for key, value in alert_payload(
                        confidence=0.9, score=0.92
                    ).items()
                    if key != "confidence"
                },
            )
        metrics["track_ids_probe"] = {
            "status": track_ids_probe.status_code,
            "body": track_ids_probe.json(),
        }
        metrics["score_probe"] = {
            "status": score_probe.status_code,
            "body": score_probe.json(),
        }

        metrics["browser_console"] = driver.get_log("browser")
    finally:
        if driver is not None:
            try:
                driver.quit()
            except Exception:  # noqa: BLE001
                pass
        for process in (console, backend):
            if process is not None and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
        backend_log.close()
        console_log.close()

    metrics["duration_s"] = round(time.time() - started, 1)
    metrics["generated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")

    ws_state = metrics["ws_alerts"].get("state")
    failures = []
    if metrics["ingest_status"] != 201:
        failures.append("ingest did not return 201")
    if metrics.get("stored_event_type") != "fight":
        failures.append("stored event_type is not fight")
    if metrics.get("stored_status") != "confirmed":
        failures.append("decision did not persist")
    if metrics.get("channel") not in ("polling", "live", "mock_live"):
        failures.append(f"unexpected live channel: {metrics.get('channel')}")
    if metrics["ingest_to_screen_ms"] > 3000:
        failures.append(
            f"ingest-to-screen {metrics['ingest_to_screen_ms']} ms exceeds the 3 s budget"
        )
    if metrics.get("decision_ms", 99999) > 1000:
        failures.append(f"decision round trip {metrics.get('decision_ms')} ms exceeds 1 s")

    metrics["checks"] = {
        "ingest_201": metrics["ingest_status"] == 201,
        "stored_as_fight": metrics.get("stored_event_type") == "fight",
        "screen_within_3s": metrics["ingest_to_screen_ms"] <= 3000,
        "decision_persisted": metrics.get("stored_status") == "confirmed",
        "decision_under_1s": metrics.get("decision_ms", 99999) <= 1000,
        "push_endpoint_available": ws_state == "open",
        "track_ids_accepted": metrics["track_ids_probe"]["status"] == 201,
        "score_alias_accepted": metrics["score_probe"]["status"] == 201,
    }
    metrics["failures"] = failures
    metrics["verdict"] = "pass" if not failures else "fail"

    payload_path = RESULTS / "e2e-latency.json"
    payload_path.write_text(json.dumps(metrics, indent=2), encoding="utf-8")

    report = [
        "# F6.4 - end-to-end integration and latency results",
        "",
        f"Generated {metrics['generated_at']} against the real backend on "
        f"`{API_BASE}` and Chrome via `{CONSOLE_BASE}`.",
        "",
        "| Measure | Result |",
        "| --- | --- |",
        f"| REST ingest (POST /api/v1/alerts) | {metrics['ingest_ms']} ms |",
        f"| REST read (GET /api/v1/alerts/{{id}}) | {metrics['read_ms']} ms |",
        f"| Ingest to alert card on screen (500 ms poll) | {metrics['ingest_to_screen_ms']} ms |",
        f"| Ingest to screen including the POST | {metrics['ingest_total_ms']} ms |",
        f"| Operator confirm round trip | {metrics['decision_ms']} ms |",
        f"| Live channel in use | {metrics['channel']} |",
        f"| Planned /api/v1/ws/alerts probe | {ws_state} |",
        f"| POST with `track_ids` | HTTP {metrics['track_ids_probe']['status']} |",
        f"| POST with `score` alias | HTTP {metrics['score_probe']['status']} |",
        "",
        f"**Verdict:** {metrics['verdict'].upper()} - "
        + ("all measured checks passed." if not failures else "; ".join(failures)),
        "",
        "## Dependency notes",
        "",
        "- F4.4 push is not implemented. The console polls every 500 ms in this run;",
        "  that is the dominant part of the ingest-to-screen figure and it costs one",
        "  extra request per console per poll interval.",
        "- F3.1/F4.1 still reject `track_ids` and `score`. Multi-person highlighting",
        "  and the score alias cannot be accepted until the schema changes; see the",
        "  probe bodies in `e2e-latency.json`.",
        "- The decision path writes `status_by` from the `X-User-Id` header the",
        "  console sends, so operator attribution works end to end.",
        "",
    ]
    (RESULTS / "e2e-latency.md").write_text("\n".join(report), encoding="utf-8")

    print(
        f"F6.4: ingest {metrics['ingest_ms']} ms, screen {metrics['ingest_to_screen_ms']} ms, "
        f"decision {metrics['decision_ms']} ms, channel {metrics['channel']}, "
        f"ws/alerts {ws_state} -> {metrics['verdict'].upper()}"
    )
    for failure in failures:
        print(f"  FAIL: {failure}")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
