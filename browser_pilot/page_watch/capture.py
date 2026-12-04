"""Capture visible page text with a reusable authenticated Chromium profile."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

CaptureStatus = Literal["ok", "missing", "load-failed"]


@dataclass(frozen=True)
class PageCapture:
    status: CaptureStatus
    text: str | None
    captured_at: str
    screenshot: Path | None
    error: str | None


def capture_page_content(
    url: str,
    selector: str,
    *,
    screenshot_path: str | Path | None = None,
    headed: bool = False,
    profile_dir: str | Path | None = None,
) -> PageCapture:
    """Read a visible selector in a persistent Playwright Chromium session.

    The default profile is shared between invocations, so cookies and other
    browser state established by a headed run remain available to later checks.
    """
    configured_profile = profile_dir or os.environ.get("BROWSER_PILOT_PROFILE")
    user_data_dir = Path(configured_profile).expanduser() if configured_profile else (
        Path.home() / ".local" / "share" / "browser-pilot" / "chromium-profile"
    )
    user_data_dir.mkdir(parents=True, exist_ok=True)
    state_file = user_data_dir / "storage-state.json"
    screenshot = Path(screenshot_path).expanduser() if screenshot_path else None
    if screenshot is not None:
        screenshot.parent.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            str(user_data_dir), headless=not headed
        )
        try:
            if state_file.is_file():
                saved_state = json.loads(state_file.read_text(encoding="utf-8"))
                if saved_state.get("cookies"):
                    context.add_cookies(saved_state["cookies"])
            page = context.pages[0] if context.pages else context.new_page()
            try:
                response = page.goto(url, wait_until="domcontentloaded", timeout=30_000)
            except PlaywrightError as exc:
                return PageCapture(
                    "load-failed", None, _captured_at(), None, str(exc)
                )
            if response is not None and response.status >= 400:
                return PageCapture(
                    "load-failed",
                    None,
                    _captured_at(),
                    None,
                    f"Page returned HTTP {response.status}",
                )

            locator = page.locator(selector).first
            try:
                locator.wait_for(state="visible", timeout=5_000)
                text = locator.inner_text()
            except (PlaywrightTimeoutError, PlaywrightError) as exc:
                return PageCapture("missing", None, _captured_at(), None, str(exc))

            if screenshot is not None:
                locator.screenshot(path=str(screenshot))
            return PageCapture("ok", text, _captured_at(), screenshot, None)
        finally:
            try:
                context.storage_state(path=str(state_file))
                state_file.chmod(0o600)
            finally:
                context.close()


def _captured_at() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")
