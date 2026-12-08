#!/usr/bin/env python3
"""启动山序演示站，用真实 Chromium 检查响应式截图和离线预览册。"""

from __future__ import annotations

import argparse
import functools
import http.server
import json
import shutil
import subprocess
import sys
import tempfile
import threading
from datetime import datetime
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "responsive_previews"


class SilentHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass


def cli_command() -> list[str]:
    installed = shutil.which("browser-pilot")
    return [installed] if installed else [sys.executable, "-m", "browser_pilot.cli"]


def capture(
    urls: Path,
    output: Path,
    profile: Path,
    *,
    custom: bool = False,
) -> subprocess.CompletedProcess[str]:
    command = cli_command() + [
        "responsive-previews",
        str(urls),
        "--out",
        str(output),
        "--profile",
        str(profile),
        "--timeout",
        "15000",
    ]
    if custom:
        command.extend(["--viewport", "手机自定义=360x640", "--first-screen"])
    return subprocess.run(command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=120)


def check_manifest(
    path: Path,
    expected_urls: list[str],
    sizes: dict[str, tuple[int, int]],
) -> dict:
    manifest = json.loads(path.read_text(encoding="utf-8"))
    assert manifest["capture_mode"] == "full-page", manifest["capture_mode"]
    pages = manifest["pages"]
    assert [page["url"] for page in pages] == expected_urls
    images = path.parent / "images"
    successful = 0
    for page_index, page in enumerate(pages[:2], start=1):
        assert page["title"], f"第 {page_index} 页未取得标题"
        assert len(page["viewports"]) == 3
        for viewport in page["viewports"]:
            name = viewport["name"]
            assert name in sizes and viewport["ok"], viewport
            width, height = sizes[name]
            assert viewport["viewport"] == [width, height]
            assert viewport["image_size"][0] == width
            assert viewport["image_size"][1] > height, (
                page["title"],
                name,
                viewport["image_size"],
            )
            assert viewport["captured_at"] and datetime.fromisoformat(viewport["captured_at"])
            image_name = Path(viewport["screenshot"]).name
            image_path = images / image_name
            with Image.open(image_path) as image:
                assert image.format == "PNG" and list(image.size) == viewport["image_size"]
            successful += 1
    failed = pages[2]
    assert len(failed["viewports"]) == 3
    assert all(
        not item["ok"] and item["error"] and not item["screenshot"]
        for item in failed["viewports"]
    )
    assert successful == 6 and len(list(images.glob("*.png"))) == 6
    return manifest


def check_book(report: Path, unavailable_url: str) -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(offline=True, viewport={"width": 1440, "height": 1000})
        page = context.new_page()
        page.goto(report.resolve().as_uri())
        tabs = page.locator("button.page-tab")
        panels = page.locator("article.page-panel")
        assert tabs.count() == 3 and panels.count() == 3
        assert page.locator(".summary").inner_text()
        assert panels.nth(0).is_visible() and not panels.nth(1).is_visible()
        first = panels.nth(0)
        assert first.locator("h2").inner_text()
        figures = first.locator("figure.viewport")
        assert figures.count() == 3
        boxes = [figures.nth(i).bounding_box() for i in range(3)]
        assert all(box is not None for box in boxes)
        assert boxes[0]["x"] < boxes[1]["x"] < boxes[2]["x"], boxes
        desktop = first.locator('figure[data-viewport="desktop"]')
        image = desktop.locator("a.original img")
        page.wait_for_function(
            "image => image.complete && image.naturalWidth > 0",
            arg=image.element_handle(),
        )
        natural_width = image.evaluate("node => node.naturalWidth")
        assert natural_width == 1440
        with context.expect_page() as opened:
            desktop.locator("a.original").click()
        original = opened.value
        original.wait_for_load_state("load")
        assert original.url.endswith(".png")
        assert original.evaluate("document.images[0]?.naturalWidth || 0") == natural_width

        tabs.nth(1).click()
        assert panels.nth(1).is_visible() and not panels.nth(0).is_visible()
        tabs.nth(2).click()
        failure_panel = panels.nth(2)
        assert failure_panel.is_visible()
        assert unavailable_url in failure_panel.inner_text()
        errors = failure_panel.locator("p.error")
        assert errors.count() == 3
        assert all("无法采集" in error for error in errors.all_inner_texts())
        context.close()
        browser.close()


def check_first_screen(manifest_path: Path, expected_url: str) -> None:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["capture_mode"] == "first-screen"
    page = manifest["pages"][0]
    assert page["url"] == expected_url and len(page["viewports"]) == 1
    viewport = page["viewports"][0]
    assert viewport["viewport"] == [360, 640] and viewport["image_size"] == [360, 640]
    with Image.open(manifest_path.parent / "images" / Path(viewport["screenshot"]).name) as image:
        assert image.size == (360, 640)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="启动原创演示站并验证真实响应式截图与离线预览册。"
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=ROOT / "results" / "responsive-preview-smoke",
        help="烟测输出目录",
    )
    parser.add_argument(
        "--launch", action="store_true", help="完成截图后尝试打开离线预览册"
    )
    args = parser.parse_args()
    output = args.out.expanduser()
    if not output.is_absolute():
        output = ROOT / output
    output.mkdir(parents=True, exist_ok=True)
    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), functools.partial(SilentHandler, directory=str(EXAMPLE))
    )
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}"
        urls = [f"{base}/index.html", f"{base}/studio.html", f"{base}/missing.html"]
        urls_file = output / "网址清单.txt"
        urls_file.write_text("\n".join(urls) + "\n", encoding="utf-8")
        full_output = output / "全尺寸预览"
        with tempfile.TemporaryDirectory(prefix=".浏览器配置-", dir=output) as profiles:
            profile_root = Path(profiles)
            result = capture(urls_file, full_output, profile_root / "全页")
            if result.returncode != 1:
                raise RuntimeError(
                    f"包含一个 404 页面的 CLI 命令应返回 1，实际为 {result.returncode}\n"
                    f"{result.stdout}\n{result.stderr}"
                )
            print(result.stdout, end="")
            sizes = {
                "mobile": (390, 844),
                "tablet": (820, 1180),
                "desktop": (1440, 900),
            }
            check_manifest(full_output / "manifest.json", urls, sizes)
            check_book(full_output / "index.html", urls[-1])

            custom_urls = output / "单页网址.txt"
            custom_urls.write_text(urls[0] + "\n", encoding="utf-8")
            custom_output = output / "首屏自定义"
            custom_result = capture(
                custom_urls,
                custom_output,
                profile_root / "首屏",
                custom=True,
            )
            if custom_result.returncode != 0:
                raise RuntimeError(
                    f"自定义首屏命令失败：{custom_result.returncode}\n"
                    f"{custom_result.stdout}\n{custom_result.stderr}"
                )
            print(custom_result.stdout, end="")
            check_first_screen(custom_output / "manifest.json", urls[0])
            if args.launch:
                import webbrowser

                webbrowser.open((full_output / "index.html").resolve().as_uri())
            print(f"已通过离线预览册与自定义首屏验证：{full_output / 'index.html'}")
        return 0
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
