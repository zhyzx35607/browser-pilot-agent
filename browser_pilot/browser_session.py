"""Shared persistent Chromium session used by interactive browser commands."""

from __future__ import annotations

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
    configured_profile = profile or os.environ.get("BROWSER_PILOT_PROFILE")
    profile_path = (
        Path(configured_profile).expanduser()
        if configured_profile
        else (Path.home() / ".local" / "share" / "browser-pilot" / "chromium-profile")
    )
    profile_path = profile_path.resolve()
    profile_path.mkdir(parents=True, exist_ok=True)
    return playwright.chromium.launch_persistent_context(
        user_data_dir=str(profile_path),
        headless=not headed,
    )
