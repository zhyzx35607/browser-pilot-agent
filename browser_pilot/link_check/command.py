"""Run a bounded link check over explicitly supplied source pages."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from ..browser_session import open_browser_session, save_browser_session
from .checker import scan_page, source_failure_row
from .report import write_link_check_report


def run_link_check(
    urls: Sequence[str],
    output: str | Path = "link-check-report.html",
    *,
    headed: bool = False,
    profile: str | Path | None = None,
    timeout_ms: int = 10_000,
    on_progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Check links on the given pages using Browser Pilot's saved Chromium session."""
    source_urls = list(dict.fromkeys(url.strip() for url in urls if url.strip()))
    if not source_urls:
        raise ValueError("至少需要提供一个来源网页地址")
    if timeout_ms < 1:
        raise ValueError("超时时间必须大于 0")
    rows: list[dict[str, str]] = []
    request_cache: dict[str, dict[str, str]] = {}
    visited_sources: list[str] = []

    with sync_playwright() as playwright:
        context = open_browser_session(playwright, headed=headed, profile=profile)
        page = context.pages[0] if context.pages else context.new_page()
        anchor_page = context.new_page()
        anchor_cache: dict[str, dict[str, Any]] = {}
        try:
            for source_url in source_urls:
                if on_progress is not None:
                    on_progress(f"正在读取来源页面：{source_url}")
                try:
                    response = page.goto(
                        source_url,
                        wait_until="domcontentloaded",
                        timeout=timeout_ms,
                    )
                except PlaywrightError as exc:
                    visited_sources.append(source_url)
                    rows.append(source_failure_row(source_url, None, exc))
                    continue
                visited_sources.append(page.url)
                try:
                    page.wait_for_load_state(
                        "networkidle", timeout=min(timeout_ms, 2_000)
                    )
                except PlaywrightError:
                    pass
                if response is not None and response.status >= 400:
                    rows.append(source_failure_row(page.url, response.status))
                rows.extend(
                    scan_page(
                        page,
                        context,
                        source_url,
                        anchor_page=anchor_page,
                        timeout_ms=timeout_ms,
                        request_cache=request_cache,
                        anchor_cache=anchor_cache,
                        on_progress=on_progress,
                    )
                )
        finally:
            try:
                save_browser_session(context, profile=profile)
            finally:
                context.close()

    result = write_link_check_report(output, rows, visited_sources)
    result["source_pages"] = len(source_urls)
    return result
