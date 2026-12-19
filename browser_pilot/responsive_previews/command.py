"""复用 Chromium 会话，采集真实响应式截图。"""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, sync_playwright
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from ..browser_session import open_browser_session, save_browser_session
from ..screenshot_gallery.command import parse_viewport
from .report import write_preview_book

PRESETS = {
    "mobile": ("手机", (390, 844)),
    "tablet": ("平板", (820, 1180)),
    "desktop": ("桌面", (1440, 900)),
}


def resolve_viewports(
    presets: list[str] | None = None,
    custom_viewports: list[str] | None = None,
) -> list[dict[str, Any]]:
    """选择预设，或读取可重复提供的“名称=宽x高”。"""
    selected = presets or ([] if custom_viewports else list(PRESETS))
    viewports = [
        {"name": name, "label": PRESETS[name][0], "viewport": PRESETS[name][1]}
        for name in dict.fromkeys(selected)
    ]
    for value in custom_viewports or []:
        name, separator, dimensions = value.partition("=")
        name = name.strip()
        if not separator or not name:
            raise ValueError("自定义视口须使用名称=宽x高格式，例如 笔记本=1280x800")
        if any(viewport["name"] == name for viewport in viewports):
            raise ValueError(f"视口名称重复：{name}")
        viewports.append(
            {"name": name, "label": name, "viewport": parse_viewport(dimensions)}
        )
    return viewports


def run_responsive_previews(
    url_file: str | Path,
    *,
    out: str | Path,
    presets: list[str] | None = None,
    custom_viewports: list[str] | None = None,
    full_page: bool = True,
    timeout: int = 30_000,
    profile: str | Path | None = None,
    headed: bool = False,
) -> dict[str, Any]:
    """逐个视口复用持久会话，为单个网址或网址清单输出截图与预览册。"""
    source = str(url_file)
    if source.lower().startswith(("http://", "https://")):
        urls = [source]
    else:
        urls = [
            line.strip()
            for line in Path(url_file).expanduser().read_text(encoding="utf-8-sig").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
    if not urls:
        raise ValueError("网址清单中没有可采集的网址")
    viewports = resolve_viewports(presets, custom_viewports)
    output = Path(out).expanduser().resolve()
    profile = profile or os.environ.get("BROWSER_PILOT_PROFILE") or output / ".browser-profile"
    image_dir = output / "images"
    image_dir.mkdir(parents=True, exist_ok=True)
    for previous_capture in image_dir.glob("[0-9][0-9][0-9][0-9]-[0-9][0-9].png"):
        previous_capture.unlink()
    pages: list[dict[str, Any]] = [
        {"url": url, "title": "", "viewports": []} for url in urls
    ]

    with sync_playwright() as playwright:
        for viewport_index, viewport in enumerate(viewports, start=1):
            context = open_browser_session(
                playwright,
                headed=headed,
                profile=profile,
                viewport=viewport["viewport"],
                is_mobile=viewport["name"] in {"mobile", "tablet"},
            )
            try:
                for page_index, page_result in enumerate(pages, start=1):
                    screenshot = image_dir / f"{page_index:04d}-{viewport_index:02d}.png"
                    screenshot.unlink(missing_ok=True)
                    page = context.new_page()
                    try:
                        result = _capture_page(
                            page,
                            page_result["url"],
                            screenshot,
                            full_page=full_page,
                            timeout=timeout,
                        )
                    finally:
                        page.close()
                    result.update(viewport)
                    page_result["viewports"].append(result)
                    if result["ok"]:
                        page_result["title"] = result["title"]
                    else:
                        width, height = viewport["viewport"]
                        print(
                            f"采集失败（{viewport['label']} {width}x{height}）：{page_result['url']} "
                            f"— {result['error']}"
                        )
            finally:
                try:
                    save_browser_session(context, profile=profile)
                finally:
                    context.close()

    successful = sum(result["ok"] for page in pages for result in page["viewports"])
    failures = len(pages) * len(viewports) - successful
    manifest = {
        "capture_mode": "full-page" if full_page else "first-screen",
        "screenshots": successful,
        "failures": failures,
        "pages": pages,
    }
    (output / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    report = write_preview_book(pages, output / "index.html", full_page=full_page)
    print(f"已保存 {successful} 张真实截图，{failures} 次采集失败。")
    print(f"离线预览册：{report}")
    print(f"采集清单：{output / 'manifest.json'}")
    return {
        "report": report,
        "pages": pages,
        "screenshots": successful,
        "failures": failures,
    }


def _capture_page(
    page: Page,
    url: str,
    screenshot: Path,
    *,
    full_page: bool,
    timeout: int,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "ok": False,
        "title": "",
        "screenshot": "",
        "captured_at": "",
        "error": "",
        "detail": "",
        "image_size": [],
    }
    try:
        response = page.goto(url, wait_until="load", timeout=timeout)
        if response is not None and response.status >= 400:
            result["error"] = f"网页返回 HTTP {response.status}"
        else:
            title = page.title().strip() or "（页面未提供标题）"
            page.screenshot(
                path=str(screenshot), full_page=full_page, timeout=timeout,
                animations="disabled",
            )
            with Image.open(screenshot) as image:
                image_size = list(image.size)
            result.update(
                ok=True, title=title, screenshot=screenshot.name, image_size=image_size
            )
    except PlaywrightTimeoutError:
        result["error"] = f"页面加载或截图超过 {timeout / 1000:g} 秒时限"
    except (PlaywrightError, OSError) as exc:
        result["error"] = "浏览器无法打开或截取此页面"
        result["detail"] = str(exc)
    if not result["ok"]:
        screenshot.unlink(missing_ok=True)
    result["captured_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    return result
