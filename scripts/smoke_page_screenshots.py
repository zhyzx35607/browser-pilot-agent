#!/usr/bin/env python3
"""用正式 CLI 和真实 Chromium 验证批量网页截图。"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


class PageHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path != "/success":
            self.send_error(404)
            return

        body = (
            "<!doctype html><html lang='zh-CN'><meta charset='utf-8'>"
            "<title>批量截图成功页面</title><body>真实 Chromium 截图冒烟测试</body></html>"
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="browser-pilot-page-screenshots-") as temp:
        temp_dir = Path(temp)
        urls_file = temp_dir / "urls.txt"
        output_dir = temp_dir / "screenshots"
        profile = temp_dir / "browser-profile"

        server = ThreadingHTTPServer(("127.0.0.1", 0), PageHandler)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            base_url = f"http://127.0.0.1:{server.server_address[1]}"
            success_url = f"{base_url}/success"
            missing_url = f"{base_url}/missing"
            urls_file.write_text(
                f"{success_url}\n{missing_url}\n", encoding="utf-8"
            )

            command = [
                sys.executable,
                "-m",
                "browser_pilot.cli",
                "page-screenshots",
                "--urls-file",
                str(urls_file),
                "--out",
                str(output_dir),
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

            success_lines = [
                line for line in result.stdout.splitlines() if success_url in line
            ]
            failure_lines = [
                line for line in result.stdout.splitlines() if missing_url in line
            ]
            if len(success_lines) != 1 or not success_lines[0].startswith("成功: "):
                raise AssertionError(
                    f"CLI 未输出成功页面的中文逐项结果：{success_lines}"
                )
            expected_screenshot = (output_dir / "0001.png").resolve()
            if str(expected_screenshot) not in success_lines[0]:
                raise AssertionError(
                    f"成功结果未指向预期截图：{success_lines[0]}"
                )
            if (
                len(failure_lines) != 1
                or not failure_lines[0].startswith("失败: ")
                or "404" not in failure_lines[0]
            ):
                raise AssertionError(
                    f"CLI 未输出 404 页面的中文逐项失败结果：{failure_lines}"
                )
            if result.returncode != 1:
                raise RuntimeError(f"截图 CLI 退出码为 {result.returncode}")

            screenshot = expected_screenshot
            if not screenshot.is_file() or screenshot.stat().st_size == 0:
                raise AssertionError("没有生成非空 PNG 截图")
            with Image.open(screenshot) as image:
                image.verify()
                if image.format != "PNG":
                    raise AssertionError(f"截图格式不正确：{image.format}")

            print(
                f"冒烟测试通过：CLI 退出码 {result.returncode}，成功与 404 结果均已逐项输出，"
                "且已生成有效 PNG。"
            )
            return 0
        finally:
            server.shutdown()
            server.server_close()
            worker.join(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
