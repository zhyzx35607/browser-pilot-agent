"""Shared persistent Chromium session used by interactive browser commands."""

from __future__ import annotations

import json
import os
from pathlib import Path

from playwright.sync_api import BrowserContext, Playwright


def open_browser_session(
    playwright: Playwright,
    *,
    headed: bool = False,
    profile: str | Path | None = None,
) -> BrowserContext:
    """Open Browser Pilot's persistent profile, reusing its cookies and storage."""
    profile_path = browser_profile_path(profile)
    profile_path.mkdir(parents=True, exist_ok=True)
    context = playwright.chromium.launch_persistent_context(
        user_data_dir=str(profile_path),
        headless=not headed,
        accept_downloads=True,
    )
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
