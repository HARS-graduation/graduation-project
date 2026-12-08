"""Capture the console screenshots used by the F5.1 design note and F6 evidence.

Usage (from the repository root):

    python qa/fight-detection/tools/capture_screens.py
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

from selenium import webdriver
from selenium.webdriver.chrome.options import Options

ROOT = Path(__file__).resolve().parents[3]
CONSOLE = ROOT / "frontend" / "fight-alert-console" / "index.html"
DESIGN = ROOT / "frontend" / "fight-alert-console" / "docs"
EVIDENCE = ROOT / "qa" / "fight-detection" / "evidence"


def wait_ready(driver, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        state = driver.execute_script("return document.body.dataset.ready || null")
        if state in ("1", "error"):
            return state
        time.sleep(0.1)
    raise RuntimeError("console did not become ready")


def capture(driver, query: str, path: Path, element: str | None = None):
    driver.get(CONSOLE.as_uri() + query)
    wait_ready(driver)
    time.sleep(0.6)
    if element:
        node = driver.find_element("css selector", element)
        node.screenshot(str(path))
    else:
        driver.save_screenshot(str(path))


def main() -> int:
    DESIGN.mkdir(parents=True, exist_ok=True)
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    options = Options()
    options.add_argument("--headless=new")
    options.add_argument("--disable-gpu")
    options.add_argument("--hide-scrollbars")
    options.add_argument("--allow-file-access-from-files")
    options.add_argument("--force-device-scale-factor=1")
    options.add_argument("--window-size=1600,1200")
    driver = webdriver.Chrome(options=options)
    try:
        capture(
            driver,
            "?select=EVT-1001&paused=1&frame=22",
            DESIGN / "console-mock.png",
        )
        capture(
            driver,
            "?select=EVT-1001&paused=1&frame=22",
            EVIDENCE / "console-mock.png",
        )
        capture(
            driver,
            "?select=EVT-1001&paused=1&frame=22",
            EVIDENCE / "console-overlay.png",
            element="#player",
        )
        capture(
            driver,
            "?fail=offline",
            EVIDENCE / "console-offline.png",
        )
    finally:
        driver.quit()
    print("wrote frontend/fight-alert-console/docs/console-mock.png and qa evidence")
    return 0


if __name__ == "__main__":
    sys.exit(main())
