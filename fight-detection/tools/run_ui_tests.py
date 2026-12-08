"""Run the fight-console UI checks in headless Chrome.

Usage (from the repository root):

    python qa/fight-detection/tools/run_ui_tests.py

Writes qa/fight-detection/results/ui-results.json and a runner screenshot.
Requires Chrome and Selenium 4 (Selenium Manager downloads the driver).
"""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from selenium import webdriver
from selenium.webdriver.chrome.options import Options

ROOT = Path(__file__).resolve().parents[3]
RUNNER = ROOT / "frontend" / "fight-alert-console" / "test-runner.html"
RESULTS = ROOT / "qa" / "fight-detection" / "results"
EVIDENCE = ROOT / "qa" / "fight-detection" / "evidence"


def main() -> int:
    RESULTS.mkdir(parents=True, exist_ok=True)
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    options = Options()
    options.add_argument("--headless=new")
    options.add_argument("--disable-gpu")
    options.add_argument("--hide-scrollbars")
    options.add_argument("--allow-file-access-from-files")
    options.add_argument("--force-device-scale-factor=1")
    options.add_argument("--window-size=1500,1100")
    options.set_capability("goog:loggingPrefs", {"browser": "ALL"})

    driver = webdriver.Chrome(options=options)
    driver.set_page_load_timeout(30)
    started = time.time()
    try:
        driver.get(RUNNER.as_uri())
        deadline = time.time() + 90
        while time.time() < deadline:
            if driver.execute_script("return window.__done === true"):
                break
            time.sleep(0.25)
        else:
            raise RuntimeError("UI runner did not finish in 90 s")

        results = driver.execute_script("return window.__results") or []
        console = driver.get_log("browser")
        driver.save_screenshot(str(EVIDENCE / "ui-runner.png"))
    finally:
        driver.quit()

    passed = sum(1 for row in results if row["status"] == "pass")
    failed = len(results) - passed
    payload = {
        "suite": "fight-console-ui",
        "started_at": datetime.now(timezone.utc).isoformat(),
        "duration_s": round(time.time() - started, 1),
        "total": len(results),
        "passed": passed,
        "failed": failed,
        "results": results,
        "console": console,
    }
    (RESULTS / "ui-results.json").write_text(
        json.dumps(payload, indent=2), encoding="utf-8"
    )

    width = max(len(row["name"]) for row in results) if results else 0
    for row in results:
        print(f"{row['status'].upper():4}  {row['id']:6}  {row['name']:<{width}}  {row['detail']}")
    print(f"\n{passed} passed, {failed} failed, {len(results)} checks")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
