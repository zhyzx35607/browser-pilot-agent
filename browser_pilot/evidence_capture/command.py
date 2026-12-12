"""Capture a list of web pages for an offline evidence package."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

from ..browser_session import open_browser_session, save_browser_session

Viewport = tuple[int, int]
DEFAULT_VIEWPORT: Viewport = (1280, 800)


def capture_pages(
    urls: Sequence[str],
    output_dir: str | Path,
    *,
    selector: str | None = None,
    timeout: int = 30_000,
    profile: str | Path | None = None,
    headed: bool = False,
    viewport: Viewport = DEFAULT_VIEWPORT,
) -> list[dict[str, Any]]:
    """Capture each URL as a full page, or capture the selected element."""
    if isinstance(urls, (str, bytes)):
        raise ValueError("请以网址列表传入一个或多个网址")
    page_urls = [url.strip() for url in urls]
    if not page_urls or any(not url for url in page_urls):
        raise ValueError("请提供一个或多个非空网址")
    if selector is not None and not selector.strip():
        raise ValueError("元素选择器不能为空")
    if timeout < 1:
        raise ValueError("超时毫秒数须为正整数")
    width, height = viewport
    if width < 1 or height < 1:
        raise ValueError("视口宽度和高度须为正整数")

    image_dir = Path(output_dir).expanduser().resolve()
    image_dir.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, Any]] = []

    with sync_playwright() as playwright:
        context = open_browser_session(
            playwright,
            headed=headed,
            profile=profile,
            viewport=(width, height),
        )
        try:
            for index, url in enumerate(page_urls, start=1):
                screenshot = image_dir / f"{index:04d}.png"
                screenshot.unlink(missing_ok=True)
                page = context.new_page()
                title = ""
                try:
                    response = page.goto(url, wait_until="load", timeout=timeout)
                    if response is not None and response.status >= 400:
                        results.append(
                            _failure(url, f"网页返回 HTTP {response.status}")
                        )
                        continue

                    title = page.title().strip()
                    if selector is None:
                        page.screenshot(
                            path=str(screenshot),
                            full_page=True,
                            timeout=timeout,
                            animations="disabled",
                        )
                    else:
                        page.locator(selector).first.screenshot(
                            path=str(screenshot),
                            timeout=timeout,
                            animations="disabled",
                        )
                    results.append(
                        {
                            "ok": True,
                            "url": url,
                            "title": title or "（页面未提供标题）",
                            "captured_at": _timestamp(),
                            "screenshot": screenshot.name,
                            "screenshot_path": str(screenshot),
                            "error": "",
                            "detail": "",
                        }
                    )
                except PlaywrightTimeoutError as exc:
                    screenshot.unlink(missing_ok=True)
                    message = (
                        f"页面加载或截图超过 {timeout / 1000:g} 秒时限"
                        if selector is None
                        else f"页面加载或元素截图超过 {timeout / 1000:g} 秒时限"
                    )
                    results.append(_failure(url, message, str(exc), title))
                except (PlaywrightError, OSError) as exc:
                    screenshot.unlink(missing_ok=True)
                    results.append(
                        _failure(url, "浏览器无法打开或截取此页面", str(exc), title)
                    )
                finally:
                    page.close()
        finally:
            try:
                save_browser_session(context, profile=profile)
            finally:
                context.close()

    return results


def _timestamp() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _failure(
    url: str, error: str, detail: str = "", title: str = ""
) -> dict[str, Any]:
    return {
        "ok": False,
        "url": url,
        "title": title or "（页面未提供标题）",
        "captured_at": _timestamp(),
        "screenshot": "",
        "screenshot_path": "",
        "error": error,
        "detail": detail,
    }
