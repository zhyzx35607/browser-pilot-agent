#!/usr/bin/env python3
"""用正式 CLI 和真实 Chromium 验证网页截图及页面信息保存。"""

from __future__ import annotations

import json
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
        if self.path == "/start":
            self.send_response(302)
            self.send_header("Location", "/page/final")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path != "/page/final":
            self.send_error(404)
            return

        body = (
            "<!doctype html><html lang='zh-CN'><meta charset='utf-8'>"
            "<title>本地巡检结果</title><body><h1>网页截图冒烟测试</h1>"
            "<p>页面标题和重定向后的网址应写入信息文件。</p></body></html>"
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="browser-pilot-page-capture-") as temp:
        output_dir = Path(temp)
        screenshot = output_dir / "page.png"
        info = output_dir / "page.json"
        profile = output_dir / "browser-profile"
        server = ThreadingHTTPServer(("127.0.0.1", 0), PageHandler)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            port = server.server_address[1]
            start_url = f"http://127.0.0.1:{port}/start"
            final_url = f"http://127.0.0.1:{port}/page/final"
            command = [
                sys.executable,
                "-m",
                "browser_pilot.cli",
                "screenshot-compare",
                "save",
                start_url,
                "--out",
                str(screenshot),
                "--profile",
                str(profile),
                "--viewport",
                "800x600",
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
            if result.returncode:
                raise RuntimeError(f"截图 CLI 退出码为 {result.returncode}")
            if not screenshot.is_file() or screenshot.stat().st_size == 0:
                raise AssertionError("没有生成非空 PNG 截图")
            with Image.open(screenshot) as image:
                if image.format != "PNG" or image.size != (800, 600):
                    raise AssertionError(
                        f"截图格式或尺寸不正确：{image.format}，{image.size}"
                    )
            if not info.is_file():
                raise AssertionError("没有生成页面信息 JSON 文件")
            page_info = json.loads(info.read_text(encoding="utf-8"))
            if page_info["title"] != "本地巡检结果":
                raise AssertionError(f"页面标题不正确：{page_info['title']}")
            if page_info["url"] != final_url:
                raise AssertionError(f"最终网址不正确：{page_info['url']}")
            if page_info["screenshot"] != str(screenshot.resolve()):
                raise AssertionError("JSON 中的截图路径不正确")
            if f"最终网址：{final_url}" not in result.stdout:
                raise AssertionError("CLI 未显示重定向后的最终网址")
            print("冒烟测试通过：真实 Chromium 截图、标题和最终网址均已保存。")
            return 0
        finally:
            server.shutdown()
            server.server_close()
            worker.join(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
