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
]


def run_url_audit(
    urls: list[str],
    output: str | Path,
    *,
    headed: bool = False,
    profile: str | Path | None = None,
    timeout_ms: int = 10_000,
) -> dict[str, Any]:
    """Visit each supplied URL once and write a CSV result table."""
    targets = [url.strip() for url in urls if url.strip()]
    if not targets:
        raise ValueError("至少需要提供一个网址")
    if timeout_ms < 1:
        raise ValueError("超时时间必须大于 0")

    rows: list[dict[str, str]] = []
    with sync_playwright() as playwright:
        context = open_browser_session(playwright, headed=headed, profile=profile)
        page = context.pages[0] if context.pages else context.new_page()
        try:
            for url in targets:
                row = {
                    "url": url,
                    "status": "失败",
                    "http_status": "",
                    "final_url": "",
                    "title": "",
                    "error": "",
                    "duration_ms": "",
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
                        else:
                            row["status"] = "正常"
                    else:
                        row["error"] = "未收到网页响应"
                    row["title"] = page.title()
                except PlaywrightError as exc:
                    row["final_url"] = page.url if page.url != "about:blank" else ""
                    row["title"] = _page_title(page)
                    row["error"] = _browser_error(exc)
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
    return {"csv": csv_path, "rows": rows}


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
