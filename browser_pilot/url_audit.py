"""Check explicitly supplied URLs with Browser Pilot's persistent session."""

from __future__ import annotations

import csv
import re
from pathlib import Path
from time import monotonic
from typing import Any

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from .browser_session import open_browser_session, save_browser_session


FIELDS = [
    "url",
    "status",
    "http_status",
    "final_url",
    "title",
    "error",
    "duration_ms",
    "screenshot_path",
    "screenshot_error",
]


def run_url_audit(
    urls: list[str],
    output: str | Path,
    *,
    headed: bool = False,
    profile: str | Path | None = None,
    timeout_ms: int = 10_000,
    screenshot_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Visit each supplied URL once and write a CSV result table."""
    targets = [url.strip() for url in urls if url.strip()]
    if not targets:
        raise ValueError("至少需要提供一个网址")
    if timeout_ms < 1:
        raise ValueError("超时时间必须大于 0")

    screenshot_output_dir = None
    if screenshot_dir is not None:
        screenshot_output_dir = Path(screenshot_dir).expanduser().resolve()
        screenshot_output_dir.mkdir(parents=True, exist_ok=True)

    rows: list[dict[str, str]] = []
    with sync_playwright() as playwright:
        context = open_browser_session(playwright, headed=headed, profile=profile)
        page = context.pages[0] if context.pages else context.new_page()
        try:
            for index, url in enumerate(targets, start=1):
                screenshot_path = (
                    screenshot_output_dir / f"{index:04d}.png"
                    if screenshot_output_dir is not None
                    else None
                )
                if screenshot_path is not None:
                    screenshot_path.unlink(missing_ok=True)
                row = {
                    "url": url,
                    "status": "失败",
                    "http_status": "",
                    "final_url": "",
                    "title": "",
                    "error": "",
                    "duration_ms": "",
                    "screenshot_path": "",
                    "screenshot_error": "",
                }
                started_at = monotonic()
                try:
                    response = page.goto(
                        url,
                        wait_until="domcontentloaded",
                        timeout=timeout_ms,
                    )
                    row["final_url"] = page.url
                    if response is not None:
                        row["http_status"] = str(response.status)
                        if response.status >= 400:
                            row["error"] = f"HTTP {response.status}"
                            if screenshot_path is not None:
                                row["screenshot_error"] = f"HTTP {response.status}，未截图"
                        else:
                            row["status"] = "正常"
                    else:
                        row["error"] = "未收到网页响应"
                        if screenshot_path is not None:
                            row["screenshot_error"] = "未收到网页响应，无法截图"
                    row["title"] = page.title()
                    if screenshot_path is not None and row["status"] == "正常":
                        try:
                            page.screenshot(
                                path=str(screenshot_path),
                                full_page=True,
                                timeout=timeout_ms,
                                animations="disabled",
                            )
                            row["screenshot_path"] = str(screenshot_path)
                        except (PlaywrightError, OSError) as exc:
                            screenshot_path.unlink(missing_ok=True)
                            row["screenshot_error"] = _screenshot_error(exc)
                except PlaywrightError as exc:
                    row["final_url"] = page.url if page.url != "about:blank" else ""
                    row["title"] = _page_title(page)
                    row["error"] = _browser_error(exc)
                    if screenshot_path is not None:
                        row["screenshot_error"] = f"{row['error']}，未截图"
                finally:
                    elapsed_ms = round((monotonic() - started_at) * 1000)
                    row["duration_ms"] = str(elapsed_ms)
                rows.append(row)
        finally:
            try:
                save_browser_session(context, profile=profile)
            finally:
                context.close()

    csv_path = Path(output).expanduser().resolve()
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return {
        "csv": csv_path,
        "rows": rows,
        "screenshot_dir": screenshot_output_dir,
    }


def _page_title(page: Any) -> str:
    try:
        return page.title()
    except PlaywrightError:
        return ""


def _browser_error(error: PlaywrightError) -> str:
    message = " ".join(str(error).split())
    if "timeout" in message.casefold():
        return "页面加载超时"
    network_error = re.search(r"net::([A-Z0-9_]+)", message)
    if network_error:
        return f"浏览器访问失败：{network_error.group(1)}"
    return "浏览器访问失败"


def _screenshot_error(error: Exception) -> str:
    message = " ".join(str(error).split())
    if "timeout" in message.casefold():
        return "页面截图超时"
    return f"页面截图失败：{message or type(error).__name__}"
