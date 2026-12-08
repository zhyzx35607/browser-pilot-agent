#!/usr/bin/env python3
"""启动本地示例站，用真实 Chromium 检查截图和离线画廊。"""

from __future__ import annotations

import argparse
import functools
import http.server
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path

from playwright.sync_api import sync_playwright

from browser_pilot.browser_session import save_browser_session

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_ROOT = ROOT / "examples" / "screenshot_gallery"
OUTPUT_ROOT = ROOT / ".factory" / "screenshot-smoke"


class ExampleRequestHandler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path.split("?", 1)[0] == "/members.html":
            if "retired-demo-cookie=revoked" not in self.headers.get("Cookie", ""):
                self.send_error(401, explain="需要登录示例站")
                return
            self.path = "/index.html"
        super().do_GET()

    def log_message(self, format: str, *args: object) -> None:
        pass


def wait_for_server(base_url: str, server: http.server.ThreadingHTTPServer) -> None:
    import urllib.request

    for _ in range(50):
        if not server._run_thread.is_alive():
            raise RuntimeError("本地示例站提前停止")
        try:
            with urllib.request.urlopen(f"{base_url}/index.html", timeout=1) as response:
                if response.status == 200:
                    return
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("本地示例站启动超时")


def browser_pilot_command() -> list[str]:
    executable = shutil.which("browser-pilot")
    if executable:
        return [executable]
    return [sys.executable, "-m", "browser_pilot.cli"]


def run_capture(
    urls_file: Path,
    output: Path,
    profile: Path,
    desktop: str,
    mobile: str,
    *,
    launch_gallery: bool,
) -> subprocess.CompletedProcess[str]:
    command = browser_pilot_command() + [
        "screenshots",
        str(urls_file),
        "--out",
        str(output),
        "--desktop",
        desktop,
        "--mobile",
        mobile,
        "--timeout",
        "15000",
        "--profile",
        str(profile),
    ]
    if launch_gallery:
        command.append("--launch")
    result = subprocess.run(
        command,
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=120,
    )
    print(result.stdout, end="")
    if result.stderr:
        print(result.stderr, file=sys.stderr, end="")
    return result


def validate_gallery(
    report_path: Path,
    base_url: str,
    pages: list[tuple[str, str]],
    error_url: str,
    screenshot_dir: Path,
    desktop_size: tuple[int, int],
    mobile_size: tuple[int, int],
) -> None:
    report = report_path.read_text(encoding="utf-8")
    if "page-card" not in report or "source-url" not in report:
        raise AssertionError("画廊缺少页面卡片或来源链接")
    if "无法拍摄此页面" not in report:
        raise AssertionError("失败页面没有中文说明")
    if error_url not in report:
        raise AssertionError("画廊没有显示无法访问的网址")
    if not list(screenshot_dir.glob("*.png")):
        raise AssertionError("失败页面导致所有真实截图均未保留")
    if len(list(screenshot_dir.glob("*.png"))) != len(pages) * 2:
        raise AssertionError("应恰好保留三页的六张真实截图")

    desktop_path = ROOT / ".factory" / "screenshot-gallery-desktop.png"
    mobile_path = ROOT / ".factory" / "screenshot-gallery-mobile.png"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(
            offline=True, viewport={"width": 1440, "height": 1100}
        )
        page = context.new_page()
        page.goto(report_path.resolve().as_uri())
        page.locator("article.page-card").first.wait_for()
        cards = page.locator("article.page-card")
        if cards.count() != 4:
            raise AssertionError(f"画廊应展示三页成功和一页失败，实际有 {cards.count()} 张卡片")

        expected_dates: list[str] = []
        for index, (title, url) in enumerate(pages, start=1):
            card = cards.nth(index - 1)
            if card.locator("h2").inner_text().strip() != title:
                raise AssertionError(f"第 {index} 页标题不正确")
            source = card.locator("a.source-url")
            if source.get_attribute("href") != url:
                raise AssertionError(f"第 {index} 页原网址链接不正确")
            if url not in source.inner_text():
                raise AssertionError(f"第 {index} 页没有显示原网址")
            for device, size in (("desktop", desktop_size), ("mobile", mobile_size)):
                figure = card.locator(f'figure[data-viewport="{device}"]')
                if figure.count() != 1 or figure.locator("p.error").count():
                    raise AssertionError(f"第 {index} 页缺少 {device} 实际截图")
                image_link = figure.locator("a.original")
                image = image_link.locator("img")
                target = image_link.get_attribute("href")
                image_source = image.get_attribute("src")
                if not target or target != image_source:
                    raise AssertionError(f"第 {index} 页 {device} 原图链接不正确")
                image_path = (report_path.parent / target).resolve()
                if not image_path.is_file():
                    raise AssertionError(f"第 {index} 页原图文件缺失：{image_path}")
                if image.evaluate("element => [element.naturalWidth, element.naturalHeight]") != [
                    size[0],
                    image_path_size(image_path)[1],
                ]:
                    raise AssertionError(f"第 {index} 页 {device} 原图没有在离线画廊正确加载")
                if image_path_size(image_path)[0] != size[0] or image_path_size(image_path)[1] <= size[1]:
                    raise AssertionError(f"第 {index} 页 {device} 没有生成预期的全页截图")
                timestamp = figure.locator("time")
                if timestamp.count() != 1:
                    raise AssertionError(f"第 {index} 页 {device} 缺少拍摄时间")
                raw_time = timestamp.get_attribute("datetime")
                if not raw_time:
                    raise AssertionError(f"第 {index} 页 {device} 拍摄时间为空")
                datetime.fromisoformat(raw_time)
                expected_dates.append(raw_time)

        failed_card = cards.last
        if error_url not in failed_card.locator("a.source-url").get_attribute("href"):
            raise AssertionError("失败卡片没有对应原网址")
        failures = failed_card.locator("p.error")
        if failures.count() != 2:
            raise AssertionError("失败页的桌面和手机列均需显示中文错误")
        for failure in failures.all_inner_texts():
            if not re.search(r"[\u4e00-\u9fff]", failure):
                raise AssertionError("错误说明没有中文")

        desktop_card = cards.first
        desktop_figure = desktop_card.locator('figure[data-viewport="desktop"]').bounding_box()
        mobile_figure = desktop_card.locator('figure[data-viewport="mobile"]').bounding_box()
        if desktop_figure is None or mobile_figure is None or mobile_figure["x"] <= desktop_figure["x"] + 40:
            raise AssertionError("桌面画廊没有并排展示两种视口")
        page.screenshot(path=str(desktop_path), full_page=True)

        page.set_viewport_size({"width": 390, "height": 1000})
        page.reload()
        page.locator("article.page-card").first.wait_for()
        mobile_card = page.locator("article.page-card").first
        desktop_figure = mobile_card.locator('figure[data-viewport="desktop"]').bounding_box()
        mobile_figure = mobile_card.locator('figure[data-viewport="mobile"]').bounding_box()
        if desktop_figure is None or mobile_figure is None:
            raise AssertionError("手机画廊视口未显示两种设备预览")
        if mobile_figure["y"] <= desktop_figure["y"] or abs(mobile_figure["x"] - desktop_figure["x"]) > 5:
            raise AssertionError("手机画廊未将两种视口预览改为纵向布局")
        page.screenshot(path=str(mobile_path), full_page=True)

        # 打开一张 PNG 原图，确认画廊中的链接确实可点击查看完整截图。
        image_link = page.locator('article.page-card').first.locator(
            'figure[data-viewport="desktop"] a.original'
        )
        with context.expect_page() as original_tab:
            image_link.click()
        original_image = original_tab.value
        original_image.wait_for_load_state("load")
        if not original_image.url.endswith("0001-desktop.png"):
            raise AssertionError("点击原图链接后没有打开对应的 PNG 文件")
        if original_image.evaluate("document.images[0]?.naturalWidth || 0") != desktop_size[0]:
            raise AssertionError("点击原图链接后没有打开对应的 PNG")
        context.close()
        browser.close()

    print(f"离线画廊浏览器截图：{desktop_path}")
    print(f"手机画廊浏览器截图：{mobile_path}")
    print(f"已核对 {len(pages) * 2} 张全页原图、{len(pages)} 个页面标题与原网址")


def image_path_size(path: Path) -> tuple[int, int]:
    from PIL import Image

    with Image.open(path) as image:
        return image.size


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path(".factory/screenshot-smoke"))
    parser.add_argument("--launch", action="store_true", help="在默认浏览器中打开生成的画廊")
    parser.add_argument("--desktop", default="1280x800", help="桌面截图视口尺寸")
    parser.add_argument("--mobile", default="390x844", help="手机截图视口尺寸")
    args = parser.parse_args()

    temp_root = Path(os.environ.get("TMPDIR", tempfile.gettempdir()))
    if not temp_root.is_dir():
        temp_root.mkdir(parents=True)
    output = args.out.expanduser()
    if not output.is_absolute():
        output = ROOT / output
    output = output.resolve()
    if output.exists():
        shutil.rmtree(output)
    output.mkdir(parents=True)

    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0),
        functools.partial(ExampleRequestHandler, directory=str(EXAMPLE_ROOT)),
    )
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server._run_thread = server_thread
    server_thread.start()

    try:
        base_url = f"http://127.0.0.1:{server.server_address[1]}"
        wait_for_server(base_url, server)
        pages = [
            ("野间家居 · 日常器物", f"{base_url}/index.html"),
            ("野间家居 · 空间方案", f"{base_url}/studio.html"),
            ("野间家居 · 设计手记", f"{base_url}/journal.html"),
        ]
        error_url = f"{base_url}/unavailable.html"
        profile = ROOT / ".factory" / "screenshot-smoke-profile"

        with tempfile.TemporaryDirectory(prefix="截图画廊-", dir=temp_root) as temporary_directory:
            urls_file = Path(temporary_directory) / "网址清单.txt"
            urls_file.write_text(
                "\n".join([*(url for _, url in pages), error_url]) + "\n",
                encoding="utf-8",
            )
            result = run_capture(
                urls_file,
                output,
                profile,
                args.desktop,
                args.mobile,
                launch_gallery=args.launch,
            )
        if result.returncode != 1:
            raise RuntimeError(
                "包含一个无法访问网址的命令应以状态码 1 完成\n"
                f"实际状态：{result.returncode}\n{result.stdout}\n{result.stderr}"
            )
        desktop_size = tuple(int(part) for part in args.desktop.split("x"))
        mobile_size = tuple(int(part) for part in args.mobile.split("x"))
        if len(desktop_size) != 2 or len(mobile_size) != 2:
            raise ValueError("屏幕尺寸格式应为 宽x高")
        validate_gallery(
            output / "index.html",
            base_url,
            pages,
            error_url,
            output / "images",
            desktop_size,
            mobile_size,
        )

        # 用真实登录会话 Cookie 保护本地后台页面，再用同一配置目录截取。
        cookie_profile = ROOT / ".factory" / "screenshot-cookie-profile"
        shutil.rmtree(cookie_profile, ignore_errors=True)
        with sync_playwright() as playwright:
            context = playwright.chromium.launch_persistent_context(
                str(cookie_profile), headless=True
            )
            context.add_cookies(
                [{"name": "retired-demo-cookie", "value": "expired", "url": base_url}]
            )
            save_browser_session(context, profile=cookie_profile)
            context.close()
        with tempfile.TemporaryDirectory(prefix="截图登录会话-", dir=temp_root) as temporary_directory:
            cookie_urls = Path(temporary_directory) / "网址清单.txt"
            cookie_urls.write_text(f"{base_url}/members.html\n", encoding="utf-8")
            cookie_output = ROOT / ".factory" / "screenshot-cookie"
            cookie_result = run_capture(
                cookie_urls,
                cookie_output,
                cookie_profile,
                args.desktop,
                args.mobile,
                launch_gallery=False,
            )
        if cookie_result.returncode != 0:
            raise RuntimeError(
                "共享的登录配置未能访问受保护页面\n"
                f"状态：{cookie_result.returncode}\n{cookie_result.stdout}\n{cookie_result.stderr}"
            )
        cookie_gallery = (cookie_output / "index.html").read_text(encoding="utf-8")
        if "野间家居 · 日常器物" not in cookie_gallery or "gallery-auth" in cookie_gallery:
            raise AssertionError("共享的登录会话未能截取受保护页面")
        print("已验证本地登录 Cookie 可由截图命令复用")
        print(f"示例站：{EXAMPLE_ROOT}")
        print(f"离线画廊：{output / 'index.html'}")
        return 0
    finally:
        server.shutdown()
        server.server_close()
        server_thread.join(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
