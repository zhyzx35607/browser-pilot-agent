"""Shared persistent Chromium session used by interactive browser commands."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from playwright.sync_api import BrowserContext, Playwright


def open_browser_session(
    playwright: Playwright,
    *,
    headed: bool = False,
    profile: str | Path | None = None,
    viewport: tuple[int, int] | None = None,
    is_mobile: bool = False,
) -> BrowserContext:
    """Open Browser Pilot's persistent profile, reusing its cookies and storage."""
    profile_path = browser_profile_path(profile)
    profile_path.mkdir(parents=True, exist_ok=True)
    launch_options: dict[str, Any] = {
        "user_data_dir": str(profile_path),
        "headless": not headed,
        "accept_downloads": True,
    }
    if viewport is not None:
        launch_options.update(
            viewport={"width": viewport[0], "height": viewport[1]},
            device_scale_factor=1,
        )
    if is_mobile:
        launch_options.update(is_mobile=True, has_touch=True)
    context = playwright.chromium.launch_persistent_context(**launch_options)
    state_file = profile_path / "storage-state.json"
    if state_file.is_file():
        state = json.loads(state_file.read_text(encoding="utf-8"))
        if state.get("cookies"):
            context.add_cookies(state["cookies"])
    return context


def save_browser_session(
    context: BrowserContext, *, profile: str | Path | None = None
) -> Path:
    """Persist session cookies for the next Browser Pilot command."""
    profile_path = browser_profile_path(profile)
    profile_path.mkdir(parents=True, exist_ok=True)
    state_file = profile_path / "storage-state.json"
    context.storage_state(path=str(state_file))
    state_file.chmod(0o600)
    return state_file


def browser_profile_path(profile: str | Path | None = None) -> Path:
    configured_profile = profile or os.environ.get("BROWSER_PILOT_PROFILE")
    profile_path = (
        Path(configured_profile).expanduser()
        if configured_profile
        else Path.home() / ".local" / "share" / "browser-pilot" / "chromium-profile"
    )
    return profile_path.resolve()
