#!/usr/bin/env python3
"""Smoke-test audit-urls screenshot output with local pages and Chromium.

The fixture includes one successful page and one HTTP 404 page. The script
uses the already cached Playwright browser and never installs a browser.
"""

from __future__ import annotations

import csv
import os
import shlex
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
CSV_FIELDS = [
    "url",
    "status",
    "http_status",
    "final_url",
    "title",
    "error",
    "duration_ms",
    "screenshot_path",
    "screenshot_error",
]


def _require_installed_chromium() -> Path:
    """Check Playwright's configured Chromium without installing a browser."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError(
            "找不到 Playwright；请先安装项目依赖，此冒烟测试不会安装浏览器"
        ) from exc

    with sync_playwright() as playwright:
        executable = Path(playwright.chromium.executable_path)
    if not executable.is_file():
        raise RuntimeError(
            f"找不到已安装的 Playwright Chromium：{executable}；"
            "此冒烟测试不会自动安装浏览器"
        )
    return executable


class SmokePageHandler(BaseHTTPRequestHandler):
    """Serve a deterministic success page and a real 404 response."""

    def do_GET(self) -> None:
        if self.path != "/ok":
            body = (
                "<!doctype html><html lang='zh-CN'><meta charset='utf-8'>"
                "<title>页面不存在</title><body><h1>页面不存在</h1></body></html>"
            ).encode("utf-8")
            self.send_response(404, "Not Found")
        else:
            body = (
                "<!doctype html><html lang='zh-CN'><meta charset='utf-8'>"
                "<title>批量审计截图冒烟页面</title>"
                "<body><main><h1>真实 Chromium 截图</h1>"
                "<p>audit-urls screenshot smoke test</p></main></body></html>"
            ).encode("utf-8")
            self.send_response(200, "OK")
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, _format: str, *args: object) -> None:
        del args


def _assert_png(path: Path) -> None:
    if not path.is_file() or path.stat().st_size == 0:
        raise AssertionError(f"成功页面没有生成非空截图：{path}")
    try:
        with Image.open(path) as image:
            image.verify()
        with Image.open(path) as image:
            if image.format != "PNG":
                raise AssertionError(f"截图格式不正确：{image.format}")
            if image.width < 1 or image.height < 1:
                raise AssertionError(f"截图尺寸不正确：{image.size}")
    except Exception as exc:
        if isinstance(exc, AssertionError):
            raise
        raise AssertionError(f"截图不是可解码的 PNG：{path}: {exc}") from exc


def _run_cli(arguments: list[str]) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    project_path = str(ROOT)
    existing_python_path = env.get("PYTHONPATH")
    env["PYTHONPATH"] = (
        project_path
        if not existing_python_path
        else os.pathsep.join((project_path, existing_python_path))
    )
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run(
        [sys.executable, "-m", "browser_pilot.cli", *arguments],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=120,
    )


def _read_csv(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        raise AssertionError(f"CLI 未生成 CSV 文件：{path}")
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as file:
            reader = csv.DictReader(file)
            if reader.fieldnames != CSV_FIELDS:
                raise AssertionError(
                    f"CSV 字段不符：预期 {CSV_FIELDS!r}，实际 {reader.fieldnames!r}"
                )
            return list(reader)
    except (OSError, csv.Error) as exc:
        raise AssertionError(f"无法读取有效的审计 CSV：{exc}") from exc


def main() -> int:
    chromium = _require_installed_chromium()
    print(f"使用已安装的 Chromium：{chromium}")

    server = ThreadingHTTPServer(("127.0.0.1", 0), SmokePageHandler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    host, port = server.server_address[:2]
    base_url = f"http://{host}:{port}"
    success_url = f"{base_url}/ok"
    missing_url = f"{base_url}/missing"

    try:
        with tempfile.TemporaryDirectory(
            prefix="browser-pilot-batch-page-screenshots-"
        ) as temp:
            temp_dir = Path(temp)
            urls_file = temp_dir / "urls.txt"
            csv_path = (temp_dir / "url-audit.csv").resolve()
            screenshot_dir = (temp_dir / "screenshots").resolve()
            profile_dir = temp_dir / "browser-profile"
            urls_file.write_text(
                "# audit-urls must ignore comments and blank lines\n"
                f"\n{success_url}\n{missing_url}\n",
                encoding="utf-8",
            )

            arguments = [
                "audit-urls",
                "--urls-file",
                str(urls_file),
                "--csv",
                str(csv_path),
                "--screenshot-dir",
                str(screenshot_dir),
                "--profile",
                str(profile_dir),
                "--timeout",
                "10000",
            ]
            print(f"运行命令：{shlex.join([sys.executable, '-m', 'browser_pilot.cli', *arguments])}")
            result = _run_cli(arguments)
            output = result.stdout + result.stderr
            print(output, end="")

            if result.returncode != 0:
                raise AssertionError(
                    f"audit-urls 的混合成功/失败任务应保留退出码 0，"
                    f"实际为 {result.returncode}\n{output}"
                )

            rows = _read_csv(csv_path)
            if len(rows) != 2:
                raise AssertionError(f"CSV 应有 2 条结果，实际为 {len(rows)} 条")
            if [row["url"] for row in rows] != [success_url, missing_url]:
                raise AssertionError(f"CSV 网址顺序不符：{[row['url'] for row in rows]!r}")

            success, missing = rows
            expected_screenshot = (screenshot_dir / "0001.png").resolve()
            if (success["status"], success["http_status"]) != ("正常", "200"):
                raise AssertionError(f"成功页面审计结果不符：{success!r}")
            if success["screenshot_path"] != str(expected_screenshot):
                raise AssertionError(
                    "成功页面 CSV 截图路径不符："
                    f"预期 {str(expected_screenshot)!r}，实际 {success['screenshot_path']!r}"
                )
            if success["screenshot_error"]:
                raise AssertionError(f"成功截图不应包含截图错误：{success!r}")
            if not success["duration_ms"].isdigit():
                raise AssertionError(f"成功页面加载耗时无效：{success!r}")

            if (missing["status"], missing["http_status"]) != ("失败", "404"):
                raise AssertionError(f"404 页面审计结果不符：{missing!r}")
            if missing["error"] != "HTTP 404":
                raise AssertionError(f"404 失败原因未写入 CSV：{missing!r}")
            if missing["screenshot_path"] or missing["screenshot_error"] != "HTTP 404，未截图":
                raise AssertionError(
                    f"HTTP 404 页面应明确记录未截图原因：{missing!r}"
                )
            if not missing["duration_ms"].isdigit():
                raise AssertionError(f"404 页面加载耗时无效：{missing!r}")

            _assert_png(expected_screenshot)
            pngs = sorted(screenshot_dir.glob("*.png"))
            if pngs != [expected_screenshot]:
                raise AssertionError(f"成功页和 404 页截图集合不符：{pngs}")

            if f"CSV 报告：{csv_path}" not in output:
                raise AssertionError(f"终端未显示 CSV 路径：\n{output}")
            if f"截图：{expected_screenshot}" not in output:
                raise AssertionError(f"终端未显示成功截图路径：\n{output}")
            missing_line = next(
                (line for line in output.splitlines() if missing_url in line), ""
            )
            if "[失败]" not in missing_line or "失败原因：HTTP 404" not in missing_line:
                raise AssertionError(f"终端未逐项显示 404 失败原因：\n{missing_line}\n{output}")
            if "未截图原因：HTTP 404，未截图" not in missing_line:
                raise AssertionError(f"终端未显示 404 页面未截图原因：\n{missing_line}\n{output}")
            if "检查完成：2 个网址，正常 1 个，失败 1 个。" not in output:
                raise AssertionError(f"终端汇总不符：\n{output}")

            print(
                "冒烟测试通过：audit-urls 已生成可解码的 Chromium PNG 和完整 CSV，"
                "并在终端及 CSV 中记录 HTTP 404 失败原因且不为失败页截图。"
            )
            return 0
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
