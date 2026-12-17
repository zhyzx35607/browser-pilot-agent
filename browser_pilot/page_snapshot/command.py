"""Capture one web page in Browser Pilot's persistent Chromium session."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

from ..browser_session import open_browser_session, save_browser_session
from .report import write_page_snapshot_report


def run_page_snapshot(
    url: str,
    output: str | Path,
    report: str | Path | None = None,
    *,
    timeout: int = 30_000,
    headed: bool = False,
    profile: str | Path | None = None,
) -> dict[str, Any]:
    """Navigate to ``url``, save a PNG, and write a Markdown summary.

    Relative paths are resolved from the current working directory. If no
    report path is supplied, a sibling Markdown file is derived from ``output``.
    The report links to the screenshot using a path relative to the report.
    """
    target_url = url.strip()
    if not target_url:
        raise ValueError("A page URL is required")
    if timeout < 1:
        raise ValueError("timeout must be greater than zero")

    output_path = Path(output).expanduser().resolve()
    if output_path.suffix.casefold() != ".png":
        raise ValueError("Screenshot output must use the .png extension")
    report_path = (
        Path(report).expanduser().resolve()
        if report is not None
        else output_path.with_suffix(".md")
    )
    if report_path.suffix.casefold() != ".md":
        raise ValueError("Markdown report output must use the .md extension")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.unlink(missing_ok=True)

    title = ""
    final_url = target_url
    status = "navigation_error"
    http_status: int | None = None
    load_result = "Navigation did not complete"
    screenshot_error = ""

    with sync_playwright() as playwright:
        context = open_browser_session(playwright, headed=headed, profile=profile)
        page = context.pages[0] if context.pages else context.new_page()
        try:
            try:
                response = page.goto(
                    target_url,
                    wait_until="load",
                    timeout=timeout,
                )
                final_url = _page_url(page, target_url)
                title = _page_title(page)
                if response is None:
                    status = "success"
                    load_result = "加载完成（无 HTTP 响应）"
                else:
                    http_status = response.status
                    if http_status >= 400:
                        status = "http_error"
                        load_result = f"加载失败（HTTP {http_status}）"
                    else:
                        status = "success"
                        load_result = f"加载成功（HTTP {http_status}）"
            except PlaywrightTimeoutError:
                status = "timeout"
                load_result = f"页面加载超时（超过 {timeout} 毫秒）"
                final_url = _page_url(page, target_url)
                title = _page_title(page)
            except PlaywrightError as exc:
                status = "navigation_error"
                load_result = f"页面加载失败：{_error_text(exc)}"
                final_url = _page_url(page, target_url)
                title = _page_title(page)

            try:
                page.screenshot(
                    path=str(output_path),
                    full_page=True,
                    timeout=timeout,
                    animations="disabled",
                )
            except (PlaywrightError, OSError) as exc:
                screenshot_error = _error_text(exc)
                output_path.unlink(missing_ok=True)
                if status == "success":
                    status = "capture_error"
        finally:
            try:
                save_browser_session(context, profile=profile)
            finally:
                context.close()

    title = title.strip() or "(untitled page)"
    write_page_snapshot_report(
        report_path,
        output_path=output_path,
        title=title,
        final_url=final_url,
        status=status,
        http_status=http_status,
        load_result=load_result,
        screenshot_error=screenshot_error,
    )
    return {
        "output": output_path,
        "report": report_path,
        "title": title,
        "url": final_url,
        "load_result": load_result,
        "status": status,
        "ok": status == "success" and not screenshot_error,
        "http_status": http_status,
        "screenshot_error": screenshot_error,
    }


def _page_url(page: Any, fallback: str) -> str:
    try:
        return page.url or fallback
    except PlaywrightError:
        return fallback


def _page_title(page: Any) -> str:
    try:
        return page.title()
    except PlaywrightError:
        return ""


def _error_text(error: Exception) -> str:
    return " ".join(str(error).split()) or type(error).__name__
