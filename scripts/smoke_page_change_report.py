#!/usr/bin/env python3
"""Exercise page-change reports with a real recipe replay and local Chromium page."""

from __future__ import annotations

import functools
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import urlopen

from PIL import Image, ImageChops


ROOT = Path(__file__).resolve().parents[1]
BEFORE_TITLE = "Smoke before title"
AFTER_TITLE = "Smoke after title"
BEFORE_TEXT = "Before page-change visible text"
AFTER_TEXT = "After page-change visible text"


class QuietFixtureHandler(SimpleHTTPRequestHandler):
    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, _format: str, *args: object) -> None:
        del args


class FixtureServer(ThreadingHTTPServer):
    """Serve the local page used by the real Browser Pilot CLI."""


def run_cli(*arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    project_path = str(ROOT)
    existing_python_path = environment.get("PYTHONPATH")
    environment["PYTHONPATH"] = (
        project_path
        if not existing_python_path
        else os.pathsep.join((project_path, existing_python_path))
    )
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run(
        [sys.executable, "-m", "browser_pilot.cli", *arguments],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=120,
    )


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def write_fixture(workspace: Path) -> tuple[Path, Path]:
    fixture_dir = workspace / "fixture"
    fixture_dir.mkdir()
    page_path = fixture_dir / "index.html"
    page_path.write_text(
        "<!doctype html><html lang='en'><meta charset='utf-8'>"
        f"<title>{BEFORE_TITLE}</title><main>"
        f"<h1 id='heading'>Before heading</h1><p id='detail'>{BEFORE_TEXT}</p>"
        "<button id='update' type='button' onclick=\""
        f"document.title='{AFTER_TITLE}';"
        "document.querySelector('#heading').textContent='After heading';"
        f"document.querySelector('#detail').textContent='{AFTER_TEXT}'"
        "\">Update page</button></main></html>",
        encoding="utf-8",
    )

    recipe_path = workspace / "page-change.yaml"
    recipe_path.write_text(
        "name: smoke-page-change-report\n"
        "steps:\n"
        "  - navigate:\n"
        "      url: '{{url}}'\n"
        "  - click:\n"
        "      selector: '#update'\n"
        "  - assert:\n"
        "      selector: '#heading'\n"
        "      text: After heading\n"
        "  - assert:\n"
        "      selector: '#detail'\n"
        f"      text: {AFTER_TEXT}\n",
        encoding="utf-8",
    )
    return fixture_dir, recipe_path


def verify_results(
    result: subprocess.CompletedProcess[str], report_dir: Path, page_url: str
) -> None:
    output = result.stdout + result.stderr
    if result.returncode:
        raise RuntimeError(
            f"browser-pilot 配方回放退出码为 {result.returncode}：\n{output}"
        )
    require(str(report_dir.resolve()) in output,
            f"CLI 输出未包含报告目录的真实路径：\n{output}")

    json_path = report_dir / "report.json"
    markdown_path = report_dir / "report.md"
    before_path = report_dir / "before.png"
    after_path = report_dir / "after.png"
    for path in (json_path, markdown_path, before_path, after_path):
        require(path.is_file() and path.stat().st_size > 0,
                f"页面变化报告产物不存在或为空：{path}")
        require(str(path.resolve()) in output,
                f"CLI 输出未包含报告产物的真实路径：{path.resolve()}")

    report = json.loads(json_path.read_text(encoding="utf-8"))
    require(isinstance(report, dict), "页面变化报告 JSON 不是对象")
    require(report.get("status") == "success", "页面变化报告状态不是成功")
    require("error" in report and report["error"] is None,
            "成功的页面变化报告不应记录执行错误")
    before = report.get("before")
    after = report.get("after")
    require(isinstance(before, dict), "页面变化报告 JSON 缺少执行前快照")
    require(isinstance(after, dict), "页面变化报告 JSON 缺少执行后快照")
    for side, snapshot in (("before", before), ("after", after)):
        require(snapshot.get("errors") == [], f"{side} 快照存在采集错误")
        require(snapshot.get("screenshot") == f"{side}.png",
                f"{side} 快照没有引用正确的截图")
    require(before.get("url") == "about:blank",
            "执行前快照不是在首次导航前采集的 about:blank")
    require(before.get("title") == "", "about:blank 的标题应为空")
    require(before.get("text_summary") == "",
            "about:blank 不应包含可见文本")
    require(after.get("url") == page_url, "执行后快照 URL 与本地页面不一致")
    require(after.get("title") == AFTER_TITLE, "执行后快照标题与预期不一致")
    after_text = after.get("text_summary")
    require(isinstance(after_text, str) and AFTER_TEXT in after_text
            and "After heading" in after_text and BEFORE_TEXT not in after_text,
            "执行后快照没有记录更新后的可见文本")

    markdown = markdown_path.read_text(encoding="utf-8")
    for expected in ("about:blank", page_url, AFTER_TITLE, AFTER_TEXT,
                     "before.png", "after.png"):
        require(expected in markdown,
                f"页面变化 Markdown 报告缺少 {expected!r}")

    screenshots: list[Image.Image] = []
    for path in (before_path, after_path):
        with Image.open(path) as screenshot:
            require(screenshot.format == "PNG", f"页面截图不是 PNG：{path}")
            screenshot.load()
            require(screenshot.width > 0 and screenshot.height > 0,
                    f"页面截图尺寸无效：{path}")
            screenshots.append(screenshot.convert("RGB"))
    require(screenshots[0].size == screenshots[1].size,
            "执行前后截图尺寸不一致，无法验证像素变化")
    require(ImageChops.difference(screenshots[0], screenshots[1]).getbbox() is not None,
            "执行前后截图像素完全相同，未记录真实页面变化")


def main() -> int:
    temporary_root = Path(os.environ.get("TMPDIR", tempfile.gettempdir()))
    with tempfile.TemporaryDirectory(
        prefix="browser-pilot-page-change-report-", dir=temporary_root
    ) as temporary:
        workspace = Path(temporary)
        fixture_dir, recipe_path = write_fixture(workspace)
        report_dir = workspace / "page-change-report"
        output_dir = workspace / "recipe-output"
        profile_dir = workspace / "profile"

        server = FixtureServer(
            ("127.0.0.1", 0),
            functools.partial(QuietFixtureHandler, directory=str(fixture_dir)),
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            page_url = f"http://127.0.0.1:{server.server_port}/index.html"
            for _ in range(50):
                try:
                    with urlopen(page_url, timeout=1) as response:
                        if response.status == 200:
                            break
                except OSError:
                    time.sleep(0.1)
            else:
                raise RuntimeError("本地页面变化测试服务器未启动")

            result = run_cli(
                "recipe", "replay", str(recipe_path),
                "--url", page_url,
                "--out", str(output_dir),
                "--profile", str(profile_dir),
                "--page-change-report-dir", str(report_dir),
            )
            verify_results(result, report_dir, page_url)
            print("页面变化报告冒烟测试通过，已使用真实 Chromium。")
            print(f"已核验执行前后状态、截图像素变化及报告产物：{report_dir}。")
            print(result.stdout.strip())
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
