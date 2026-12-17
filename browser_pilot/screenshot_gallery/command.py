"""Capture URL lists in authenticated Chromium sessions and build a gallery."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Playwright, sync_playwright
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from ..browser_session import open_browser_session, save_browser_session
from .report import write_gallery

Viewport = tuple[int, int]


def parse_viewport(value: str) -> Viewport:
    """Read a width and height in WIDTHxHEIGHT format."""
    try:
        width_text, height_text = value.lower().split("x", maxsplit=1)
        width, height = int(width_text), int(height_text)
    except ValueError as exc:
        raise ValueError("视口尺寸须使用宽x高格式，例如 1440x900") from exc
    if width < 1 or height < 1:
        raise ValueError("视口宽度和高度须为正整数")
    return width, height


def run_screenshots(
    url_file: str | Path,
    *,
    out: str | Path,
    desktop: Viewport,
    mobile: Viewport,
    timeout: int,
    profile: str | Path | None = None,
    headed: bool = False,
) -> dict[str, Any]:
    """Capture each URL at both sizes and write ``index.html`` and its images."""
    urls = [
        line.strip()
        for line in Path(url_file).expanduser().read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    if not urls:
        raise ValueError("网址清单中没有可拍摄的网址")

    output = Path(out).expanduser().resolve()
    image_dir = output / "images"
    image_dir.mkdir(parents=True, exist_ok=True)
    pages: list[dict[str, Any]] = []
    failures = 0

    with sync_playwright() as playwright:
        for index, url in enumerate(urls, start=1):
            page_result: dict[str, Any] = {
                "url": url,
                "title": "",
                "viewports": [],
            }
            for name, viewport in (("desktop", desktop), ("mobile", mobile)):
                screenshot = image_dir / f"{index:04d}-{name}.png"
                screenshot.unlink(missing_ok=True)
                result = _capture_viewport(
                    playwright,
                    url,
                    screenshot,
                    viewport,
                    is_mobile=name == "mobile",
                    timeout=timeout,
                    profile=profile,
                    headed=headed,
                )
                result["name"] = name
                result["viewport"] = viewport
                page_result["viewports"].append(result)
                if result["ok"]:
                    page_result["title"] = result["title"]
                else:
                    failures += 1
            pages.append(page_result)

    report = write_gallery(pages, output / "index.html")
    successful = sum(
        1
        for page in pages
        for result in page["viewports"]
        if result["ok"]
    )
    failed_items = [
        {
            "url": page["url"],
            "viewport": result["name"],
            "error": result["error"],
        }
        for page in pages
        for result in page["viewports"]
        if not result["ok"]
    ]
    return {
        "report": report,
        "pages": pages,
        "screenshots": successful,
        "failures": failures,
        "failed_items": failed_items,
    }


def _capture_viewport(
    playwright: Playwright,
    url: str,
    screenshot: Path,
    viewport: Viewport,
    *,
    is_mobile: bool,
    timeout: int,
    profile: str | Path | None,
    headed: bool,
) -> dict[str, Any]:
    """Capture one viewport and return an explicit failure instead of a fake image."""
    context = open_browser_session(
        playwright,
        headed=headed,
        profile=profile,
        viewport=viewport,
        is_mobile=is_mobile,
    )
    try:
        page = context.new_page()
        response = page.goto(url, wait_until="load", timeout=timeout)
        if response is not None and response.status >= 400:
            return _failure(f"网页返回 HTTP {response.status}")

        title = page.title().strip() or "（页面未提供标题）"
        page.screenshot(path=str(screenshot), full_page=True, timeout=timeout)
        return {
            "ok": True,
            "title": title,
            "screenshot": screenshot.name,
            "captured_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "error": "",
            "detail": "",
        }
    except PlaywrightTimeoutError:
        screenshot.unlink(missing_ok=True)
        return _failure(f"页面加载或截图超过 {timeout / 1000:g} 秒时限")
    except (PlaywrightError, OSError) as exc:
        screenshot.unlink(missing_ok=True)
        return _failure("浏览器无法打开或截取此页面", str(exc))
    finally:
        try:
            save_browser_session(context, profile=profile)
        finally:
            context.close()


def _failure(message: str, detail: str = "") -> dict[str, Any]:
    return {
        "ok": False,
        "title": "",
        "screenshot": "",
        "captured_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "error": message,
        "detail": detail,
    }
