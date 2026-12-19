#!/usr/bin/env python3
"""用真实 CLI 和 Chromium 核验多视口截图及离线预览。"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
VIEWPORTS = {
    "mobile": (390, 844),
    "tablet": (820, 1180),
    "desktop": (1440, 900),
}
SITE = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>山野手记</title><style>
* { box-sizing: border-box; }
body { margin: 0; font: 16px/1.5 sans-serif; color: #24352b; }
header, main { width: min(1120px, calc(100% - 48px)); margin: auto; }
header { min-height: 76px; display: flex; align-items: center;
  justify-content: space-between; border-bottom: 1px solid #ccd5ce; }
.brand { font-weight: 700; }
.menu-toggle { display: none; }
nav { display: flex; gap: 24px; }
nav a { color: #285b43; }
main { padding: 32px 0 64px; }
.cards { display: grid; grid-template-columns: repeat(3, 1fr); gap: 20px; }
.card { min-height: 180px; padding: 20px; border: 1px solid #ccd5ce; }
.card:nth-child(1) { background: #f4ded8; }
.card:nth-child(2) { background: #dce9df; }
.card:nth-child(3) { background: #f3e9cf; }
@media (max-width: 900px) { .cards { grid-template-columns: repeat(2, 1fr); } }
@media (max-width: 600px) {
  header, main { width: calc(100% - 32px); }
  .menu-toggle { display: inline-flex; }
  nav { display: none; position: absolute; top: 64px; right: 16px;
    padding: 16px; flex-direction: column; background: white; }
  nav[data-open="true"] { display: flex; }
  .cards { grid-template-columns: 1fr; }
}
</style></head><body><header><span class="brand">山野手记</span>
<button class="menu-toggle" aria-expanded="false" aria-controls="primary-nav">菜单</button>
<nav id="primary-nav" aria-label="主导航"><a href="#overview">概览</a>
<a href="#notes">手记</a><a href="#about">关于</a></nav></header>
<main id="overview"><h1>为户外时光留些空间</h1>
<section class="cards" aria-label="精选装备"><article class="card">轻便外套</article>
<article class="card">徒步背包</article><article class="card">保暖衣物</article></section>
</main><script>const button = document.querySelector('.menu-toggle');
const nav = document.querySelector('#primary-nav');
button.addEventListener('click', () => {
  const expanded = button.getAttribute('aria-expanded') !== 'true';
  button.setAttribute('aria-expanded', String(expanded));
  nav.dataset.open = String(expanded);
});</script></body></html>"""


class SiteHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if urlsplit(self.path).path != "/":
            self.send_error(404)
            return
        body = SITE.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


def cli_prefix() -> list[str]:
    local = Path(sys.executable).resolve().parent / "browser-pilot"
    if local.is_file() and os.access(local, os.X_OK):
        return [str(local)]
    installed = shutil.which("browser-pilot")
    return [installed] if installed else [sys.executable, "-m", "browser_pilot.cli"]


def save_records(output: Path, records: list[dict[str, object]]) -> None:
    (output / "cli-results.json").write_text(
        json.dumps(records, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def run_cli(
    output: Path,
    records: list[dict[str, object]],
    *,
    url: str,
    destination: Path,
    expected_status: int,
) -> subprocess.CompletedProcess[str]:
    command = cli_prefix() + [
        "responsive-previews", url, "--out", str(destination), "--timeout", "15000"
    ]
    environment = os.environ.copy()
    environment.pop("BROWSER_PILOT_PROFILE", None)
    result = subprocess.run(
        command,
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    records.append(
        {
            "command": command,
            "returncode": result.returncode,
            "expected_returncode": expected_status,
            "stdout": result.stdout,
            "stderr": result.stderr,
        }
    )
    save_records(output, records)
    print(result.stdout, end="")
    if result.stderr:
        print(result.stderr, file=sys.stderr, end="")
    assert result.returncode == expected_status, (
        f"命令退出码为 {result.returncode}，预期 {expected_status}；记录见 {output}"
    )
    return result


def check_manifest(destination: Path, url: str, *, success: bool) -> None:
    manifest = json.loads((destination / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["capture_mode"] == "full-page"
    assert len(manifest["pages"]) == 1
    page = manifest["pages"][0]
    assert page["url"] == url
    assert len(page["viewports"]) == len(VIEWPORTS)
    for capture in page["viewports"]:
        name = capture["name"]
        width, height = VIEWPORTS[name]
        assert capture["viewport"] == [width, height]
        assert capture["ok"] is success, capture
        if success:
            image_path = destination / "images" / Path(capture["screenshot"]).name
            with Image.open(image_path) as image:
                assert image.format == "PNG"
                assert image.width == width and image.height >= height
                assert list(image.size) == capture["image_size"]
        else:
            assert capture["error"] and not capture["screenshot"]
    assert manifest["screenshots"] == (len(VIEWPORTS) if success else 0)
    assert manifest["failures"] == (0 if success else len(VIEWPORTS))


def check_site_layout(url: str) -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        for name, (width, height) in VIEWPORTS.items():
            page = browser.new_page(viewport={"width": width, "height": height})
            response = page.goto(url, wait_until="load")
            assert response is not None and response.status == 200
            assert page.get_by_role("heading", name="为户外时光留些空间").is_visible()
            navigation = page.locator("#primary-nav")
            menu = page.get_by_role("button", name="菜单")
            if name == "mobile":
                assert menu.is_visible() and not navigation.is_visible()
                menu.click()
                assert menu.get_attribute("aria-expanded") == "true"
                assert navigation.is_visible()
            else:
                assert not menu.is_visible() and navigation.is_visible()
            columns = page.locator(".cards").evaluate(
                "element => getComputedStyle(element).gridTemplateColumns.split(' ').length"
            )
            assert columns == {"mobile": 1, "tablet": 2, "desktop": 3}[name]
            page.close()
        browser.close()


def check_offline_previews(success_book: Path, failure_book: Path) -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(offline=True)
        page = context.new_page()
        page.goto(success_book.resolve().as_uri(), wait_until="load")
        page.wait_for_function(
            "() => [...document.querySelectorAll('img')].length === 3 && "
            "[...document.querySelectorAll('img')].every(image => "
            "image.complete && image.naturalWidth > 0)"
        )
        for name, (width, _) in VIEWPORTS.items():
            image = page.locator(f'figure[data-viewport="{name}"] img')
            assert image.evaluate("node => node.naturalWidth") == width
        with context.expect_page() as opened:
            page.locator('figure[data-viewport="desktop"] a.original').click()
        original = opened.value
        original.wait_for_load_state("load")
        assert original.url.endswith(".png")
        assert original.evaluate("document.images[0].naturalWidth") == VIEWPORTS["desktop"][0]

        failure = context.new_page()
        failure.goto(failure_book.resolve().as_uri(), wait_until="load")
        messages = failure.locator(".failure .error").all_inner_texts()
        assert len(messages) == len(VIEWPORTS)
        for name, (width, height) in VIEWPORTS.items():
            message = failure.locator(f'figure[data-viewport="{name}"] .error').inner_text()
            assert "无法采集" in message and f"{width} × {height}" in message
        context.close()
        browser.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="验证多视口截图 CLI 和离线预览。")
    parser.add_argument("--out", type=Path, help="烟测产物目录；省略时使用系统临时目录")
    args = parser.parse_args()
    if args.out is None:
        output = Path(tempfile.mkdtemp(prefix="browser-pilot-responsive-screenshots-"))
        assert output.resolve().is_relative_to(Path(tempfile.gettempdir()).resolve())
    else:
        output = args.out.expanduser()
        if not output.is_absolute():
            output = ROOT / output
        output.mkdir(parents=True, exist_ok=True)
        output = output.resolve()

    server = ThreadingHTTPServer(("127.0.0.1", 0), SiteHandler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        base_url = f"http://127.0.0.1:{server.server_address[1]}"
        success_url = f"{base_url}/"
        failure_url = f"{base_url}/missing"
        records: list[dict[str, object]] = []
        success_output = output / "success"
        run_cli(
            output, records, url=success_url, destination=success_output, expected_status=0
        )
        check_manifest(success_output, success_url, success=True)

        failure_output = output / "failure"
        failed = run_cli(
            output, records, url=failure_url, destination=failure_output, expected_status=1
        )
        assert all(f"{width}x{height}" in failed.stdout for width, height in VIEWPORTS.values())
        check_manifest(failure_output, failure_url, success=False)

        check_site_layout(success_url)
        check_offline_previews(
            success_output / "index.html", failure_output / "index.html"
        )
        print(f"响应式截图烟测通过，命令记录与产物保存在：{output}")
        return 0
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
