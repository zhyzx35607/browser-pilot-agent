#!/usr/bin/env python3
"""Use the CLI to capture one local page before and after a real visual change."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class PageStateServer(ThreadingHTTPServer):
    page_state = "before"


class PageHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        state = self.server.page_state  # type: ignore[attr-defined]
        if self.path != "/compare-me":
            self.send_error(404)
            return
        changed = state == "after"
        title = "改版后的价格面板" if changed else "价格面板"
        color = "#cf4b18" if changed else "#2463eb"
        body = f"""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><title>{title}</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; color: #202938; font: 18px/1.5 sans-serif; background: #f4f6f9; }}
  header {{ height: 88px; padding: 24px 40px; background: white; border-bottom: 1px solid #d9dee7; }}
  main {{ width: 760px; margin: 32px auto; }}
  .changed-area {{ height: 200px; padding: 24px 28px; color: white; background: {color}; }}
  .changed-area p {{ margin-top: 12px; }}
  .details {{ height: 230px; margin-top: 24px; padding: 24px 28px; background: white; }}
</style>
<header>本地商品目录</header>
<main><section class="changed-area"><strong>{title}</strong>
  <p>页面版本：{'第二版' if changed else '第一版'}</p>
</section><section class="details"><h2>商品说明</h2><p>此区域保持不变，用于确认差异只来自真实改版内容。</p></section></main>
</html>""".encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


def run_cli(*arguments: str) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        [sys.executable, "-m", "browser_pilot.cli", *arguments],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    if result.returncode:
        raise RuntimeError(
            f"命令执行失败：{' '.join(arguments)}\n"
            f"标准输出：\n{result.stdout}\n标准错误：\n{result.stderr}"
        )
    if result.stdout:
        print(result.stdout, end="")
    return result


def open_image_in_browser(image_path: Path) -> None:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(image_path.resolve().as_uri(), wait_until="load")
        page.wait_for_function(
            "document.images.length === 1 && document.images[0].naturalWidth > 0"
        )
        width = page.locator("img").evaluate("image => image.naturalWidth")
        if width != 1280:
            raise RuntimeError(f"差异图在浏览器中的宽度异常：{width}")
        browser.close()


def verify_picker_flow(
    page,
    report_path: Path,
    before: Path,
    after: Path,
    download_path: Path,
) -> None:
    """Exercise the offline report's local image picker in Chromium."""
    page.goto(report_path.resolve().as_uri(), wait_until="load")
    before_input = page.locator('[data-testid="compare-before-file"]')
    after_input = page.locator('[data-testid="compare-after-file"]')
    generate = page.locator('[data-testid="compare-generate"]')
    diff = page.locator('[data-testid="compare-diff"]')
    download_link = page.locator('[data-testid="compare-download"]')
    status = page.locator("#compare-status")

    before_input.set_input_files(str(before))
    if not generate.is_disabled():
        raise RuntimeError("只选择一张图片时，生成按钮应保持禁用")
    after_input.set_input_files(str(after))
    if generate.is_disabled():
        raise RuntimeError("选择两张图片后，生成按钮仍处于禁用状态")

    generate.click()
    page.wait_for_function(
        "() => document.querySelector('#compare-status')"
        ".textContent.includes('差异图已生成')"
    )
    page.wait_for_function(
        "() => document.querySelector('[data-testid=compare-download]')"
        ".href.startsWith('blob:')"
    )
    width = diff.evaluate("canvas => canvas.width")
    height = diff.evaluate("canvas => canvas.height")
    if width != 1280 or height < 400:
        raise RuntimeError(f"页面差异预览尺寸异常：{width} × {height}")
    pixel = diff.evaluate(
        "canvas => [...canvas.getContext('2d').getImageData(640, 220, 1, 1).data]"
    )
    if pixel != [255, 0, 0, 255]:
        raise RuntimeError(f"差异预览未以红色标记真实改版区域：{pixel}")
    if not status.inner_text().startswith("差异图已生成"):
        raise RuntimeError("比较页面没有报告差异图已生成")

    with page.expect_download() as pending_download:
        download_link.click()
    pending_download.value.save_as(str(download_path))


def verify_download(path: Path, expected_size: tuple[int, int]) -> None:
    from PIL import Image

    if not path.is_file():
        raise RuntimeError(f"比较页面没有下载差异图：{path}")
    with Image.open(path) as image:
        if image.format != "PNG" or image.size != expected_size:
            raise RuntimeError(
                f"下载文件不是预期 PNG：格式 {image.format}，尺寸 {image.size}"
            )
        if image.convert("RGB").getpixel((640, 220)) != (255, 0, 0):
            raise RuntimeError("下载的 PNG 没有标出真实改版区域")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        type=Path,
        default=ROOT / "results" / "screenshot-compare-smoke",
        help="烟测产物目录",
    )
    args = parser.parse_args()
    output = args.out.expanduser()
    if not output.is_absolute():
        output = ROOT / output
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    before = output / "before.png"
    after = output / "after.png"
    comparison = output / "comparison"
    gallery = output / "gallery"
    urls_file = output / "gallery-urls.txt"
    before.unlink(missing_ok=True)
    after.unlink(missing_ok=True)
    urls_file.unlink(missing_ok=True)
    (output / "report-diff-download.png").unlink(missing_ok=True)
    (output / "gallery-diff-download.png").unlink(missing_ok=True)
    for filename in ("diff.png", "side-by-side.png", "report.html", "manifest.json"):
        (comparison / filename).unlink(missing_ok=True)

    server = PageStateServer(("127.0.0.1", 0), PageHandler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/compare-me"
        profile = output / "browser-profile"
        run_cli(
            "screenshot-compare", "save", url, "--out", str(before),
            "--profile", str(profile), "--viewport", "1280x800",
        )
        server.page_state = "after"
        run_cli(
            "screenshot-compare", "save", url, "--out", str(after),
            "--profile", str(profile), "--viewport", "1280x800",
        )
        run_cli(
            "screenshot-compare", "compare", str(before), str(after),
            "--out", str(comparison),
        )

        urls_file.write_text(url + "\n", encoding="utf-8")
        run_cli(
            "screenshots", str(urls_file), "--out", str(gallery),
            "--desktop", "1280x800", "--mobile", "390x844",
            "--timeout", "15000",
        )
        gallery_capture = gallery / "images" / "0001-desktop.png"
        if not gallery_capture.is_file():
            raise RuntimeError("截图画廊命令没有生成真实网页截图")

        from PIL import Image

        diff_path = comparison / "diff.png"
        side_path = comparison / "side-by-side.png"
        manifest_path = comparison / "manifest.json"
        if not all(path.is_file() for path in (before, after, diff_path, side_path, manifest_path)):
            raise RuntimeError("截图比较未生成完整的 PNG 和结果清单")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest["changed_pixels"] <= 0:
            raise RuntimeError("比较结果没有检测到页面像素变化")
        with Image.open(before) as before_image, Image.open(after) as after_image, Image.open(diff_path) as diff_image:
            expected_size = before_image.size
            if before_image.width != 1280 or after_image.size != before_image.size:
                raise RuntimeError(
                    f"前后截图尺寸异常：{before_image.size} -> {after_image.size}"
                )
            if diff_image.size != before_image.size:
                raise RuntimeError(f"差异图尺寸异常：{diff_image.size}")
            # This point is inside the fixture's solid-color panel and outside its text.
            sample = (640, 220)
            if before_image.convert("RGB").getpixel(sample) == after_image.convert("RGB").getpixel(sample):
                raise RuntimeError("真实改版区域在前后截图中没有变化")
            if diff_image.convert("RGB").getpixel(sample) != (255, 0, 0):
                raise RuntimeError("差异图没有在真实改版区域用红色标出变化")
        open_image_in_browser(diff_path)

        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                context = browser.new_context(accept_downloads=True)
                page = context.new_page()
                report_download = output / "report-diff-download.png"
                gallery_download = output / "gallery-diff-download.png"
                verify_picker_flow(
                    page, comparison / "report.html", before, after, report_download
                )
                verify_download(report_download, expected_size)
                verify_picker_flow(
                    page, gallery / "index.html", before, after, gallery_download
                )
                verify_download(gallery_download, expected_size)
                context.close()
            finally:
                browser.close()
        print(
            f"本地网页截图比较烟测通过：检测到 {manifest['changed_pixels']:,} 个变化像素；"
            "比较报告与截图画廊均可选图、预览并下载差异 PNG。"
        )
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
