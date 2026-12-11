"""Run an accessibility review in Browser Pilot's saved Chromium session."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from ..browser_session import open_browser_session, save_browser_session
from .checker import check_page
from .report import SEVERITIES, write_accessibility_report


SEVERITY_GROUPS = {
    "critical": {"critical"},
    "serious": {"serious"},
    "moderate": {"moderate"},
    "minor": {"minor"},
    "紧急": {"critical"},
    "严重": {"critical", "serious"},
    "警告": {"moderate"},
    "提示": {"minor"},
}


def run_accessibility_review(
    url: str,
    output: str | Path = "accessibility-review",
    *,
    profile: str | Path | None = None,
    headed: bool = False,
    timeout_ms: int = 10_000,
    severity: str | None = None,
) -> dict[str, Any]:
    """Check one page and write findings using the persistent browser profile."""
    target_url = url.strip()
    if not target_url:
        raise ValueError("请提供要检查的网页地址")
    if timeout_ms < 1:
        raise ValueError("超时时间必须大于 0")
    selected = _severity_filter(severity)

    with sync_playwright() as playwright:
        context = open_browser_session(playwright, headed=headed, profile=profile)
        page = context.pages[0] if context.pages else context.new_page()
        try:
            try:
                page.goto(
                    target_url,
                    wait_until="domcontentloaded",
                    timeout=timeout_ms,
                )
            except PlaywrightError as exc:
                raise RuntimeError(f"无法打开网页：{target_url}（{exc}）") from exc
            rows = check_page(page)
            if selected is not None:
                rows = [row for row in rows if row["severity"] in selected]
            source_url = page.url or target_url
        finally:
            try:
                save_browser_session(context, profile=profile)
            finally:
                context.close()

    return write_accessibility_report(output, rows, source_url)


def _severity_filter(value: str | None) -> set[str] | None:
    if value is None or not value.strip():
        return None
    key = value.strip().casefold() if value.strip().isascii() else value.strip()
    if key == "all":
        return None
    selected = SEVERITY_GROUPS.get(key)
    if selected is None or not selected.issubset(set(SEVERITIES)):
        choices = "all、critical、serious、moderate、minor、紧急、严重、警告、提示"
        raise ValueError(f"严重程度无效，可选值：{choices}")
    return selected
