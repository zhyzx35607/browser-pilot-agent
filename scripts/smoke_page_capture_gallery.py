#!/usr/bin/env python3
"""用正式 CLI 和已安装的 Chromium 验证截图画廊成功及失败页面。"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
PAGE_TITLE = "本地页面采集成功"
VIEWPORTS = {"desktop": (800, 600), "mobile": (390, 844)}


class PageHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path != "/success":
            self.send_error(404)
            return

        body = (
            "<!doctype html><html lang='zh-CN'><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width, initial-scale=1'>"
            f"<title>{PAGE_TITLE}</title><body><h1>截图画廊烟测</h1>"
            "<p>由真实 Chromium 采集的本地页面。</p></body></html>"
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


def browser_pilot_command() -> list[str]:
    executable = shutil.which("browser-pilot")
    if executable:
        return [executable]
    return [sys.executable, "-m", "browser_pilot.cli"]


def validate_gallery(report_path: Path) -> None:
    errors: list[str] = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            for name, (width, height) in VIEWPORTS.items():
                context = browser.new_context(
                    offline=True,
                    viewport={"width": width, "height": height},
                    is_mobile=name == "mobile",
                    has_touch=name == "mobile",
                )
                page = context.new_page()
                page.on("pageerror", lambda error: errors.append(f"pageerror: {error}"))
                page.on(
                    "console",
                    lambda message: errors.append(f"console.error: {message.text}")
                    if message.type == "error" else None,
                )
                page.on(
                    "response",
                    lambda response: errors.append(f"HTTP {response.status}: {response.url}")
                    if response.status >= 500 else None,
                )
                page.goto(report_path.resolve().as_uri(), timeout=10000)
                if page.evaluate("[innerWidth, innerHeight]") != [width, height]:
                    raise AssertionError(f"离线画廊 {name} 视口尺寸不正确")
                if page.locator("img").count() != 2:
                    raise AssertionError("离线画廊应展示两张成功截图")
                for device, size in VIEWPORTS.items():
                    image = page.locator(f'figure[data-viewport="{device}"] img')
                    image.scroll_into_view_if_needed(timeout=10000)
                    image.evaluate("image => image.decode()")
                    loaded = image.evaluate(
                        "image => [image.complete, image.naturalWidth, image.naturalHeight]"
                    )
                    if loaded != [True, *size]:
                        raise AssertionError(f"离线画廊 {name} 未完整加载 {device} 截图：{loaded}")
                context.close()
        finally:
            browser.close()
    if errors:
        raise AssertionError("离线画廊出现浏览器错误：" + "; ".join(errors))
    print("离线画廊验证：800×600、390×844 视口图片完整加载；pageerror=0、console.error=0、HTTP5xx=0。")


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="browser-pilot-page-capture-gallery-") as temp:
        temp_dir = Path(temp)
        urls_file = temp_dir / "urls.txt"
        output_dir = temp_dir / "gallery"
        profile = temp_dir / "browser-profile"

        server = ThreadingHTTPServer(("127.0.0.1", 0), PageHandler)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            base_url = f"http://127.0.0.1:{server.server_address[1]}"
            success_url = f"{base_url}/success"
            failure_url = f"{base_url}/missing"
            urls_file.write_text(f"{success_url}\n{failure_url}\n", encoding="utf-8")

            command = browser_pilot_command() + [
                "screenshots",
                str(urls_file),
                "--out",
                str(output_dir),
                "--desktop",
                "800x600",
                "--mobile",
                "390x844",
                "--timeout",
                "10000",
                "--profile",
                str(profile),
            ]
            print(f"运行命令：{' '.join(command)}")
            result = subprocess.run(
                command,
                cwd=ROOT,
                env=os.environ.copy(),
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
                timeout=120,
            )
            print(result.stdout, end="")
            if result.stderr:
                print(result.stderr, file=sys.stderr, end="")
            if result.returncode != 1:
                raise RuntimeError(
                    f"截图画廊 CLI 退出码为 {result.returncode}，预期有失败页时为 1"
                )

            report_path = output_dir / "index.html"
            if f"离线画廊：{report_path.resolve()}" not in result.stdout:
                raise AssertionError("CLI 没有报告生成的截图索引路径")
            for device in VIEWPORTS:
                expected_failure = (
                    f"拍摄失败（{device}）：{failure_url} — 网页返回 HTTP 404"
                )
                if expected_failure not in result.stderr:
                    raise AssertionError(f"CLI 没有报告 {device} 失败网址：{failure_url}")
            if not report_path.is_file():
                raise AssertionError("CLI 没有生成 index.html")
            report = report_path.read_text(encoding="utf-8")
            for expected in (success_url, failure_url, PAGE_TITLE):
                if expected not in report:
                    raise AssertionError(f"index.html 缺少页面信息：{expected}")
            if "0001-desktop.png" not in report or "0001-mobile.png" not in report:
                raise AssertionError("index.html 未展示成功页面的桌面和手机截图")
            if "2 张截图 · 2 次失败" not in report:
                raise AssertionError("index.html 未显示成功截图数和失败次数")
            if "无法拍摄此页面：网页返回 HTTP 404" not in report:
                raise AssertionError("index.html 未显示失败页面的 HTTP 404 信息")

            for device, size in VIEWPORTS.items():
                screenshot = output_dir / "images" / f"0001-{device}.png"
                if not screenshot.is_file() or screenshot.stat().st_size == 0:
                    raise AssertionError(f"没有生成非空 PNG：{screenshot}")
                with Image.open(screenshot) as image:
                    if image.format != "PNG" or image.size != size:
                        raise AssertionError(f"截图 PNG 格式或尺寸不正确：{screenshot}")
                    image.verify()

            validate_gallery(report_path)
            print("烟测通过：真实 Chromium 截图及画廊成功、失败信息均已验证。")
            return 0
        finally:
            server.shutdown()
            server.server_close()
            worker.join(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
