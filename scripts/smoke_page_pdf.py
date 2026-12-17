#!/usr/bin/env python3
"""用正式 CLI 和真实 Chromium 验证批量网页 PDF 导出。"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class PageHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/missing":
            self.send_error(404)
            return
        if self.path not in {"/success-before", "/success-after"}:
            self.send_error(404)
            return

        body = (
            "<!doctype html><html lang='zh-CN'><meta charset='utf-8'>"
            "<title>批量 PDF 成功页面</title>"
            "<body><h1>真实 Chromium PDF 冒烟测试</h1>"
            "<p>中文页面内容可打印。</p></body></html>"
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="browser-pilot-page-pdfs-") as temp:
        temp_dir = Path(temp)
        urls_file = temp_dir / "urls.txt"
        output_dir = temp_dir / "pdfs"
        profile = temp_dir / "browser-profile"

        server = ThreadingHTTPServer(("127.0.0.1", 0), PageHandler)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            base_url = f"http://127.0.0.1:{server.server_address[1]}"
            before_url = f"{base_url}/success-before"
            missing_url = f"{base_url}/missing"
            after_url = f"{base_url}/success-after"
            urls_file.write_text(
                f"{before_url}\n{missing_url}\n{after_url}\n", encoding="utf-8"
            )

            command = [
                sys.executable,
                "-m",
                "browser_pilot.cli",
                "page-pdfs",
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
                timeout=180,
            )
            print(result.stdout, end="")
            if result.stderr:
                print(result.stderr, file=sys.stderr, end="")

            lines = result.stdout.splitlines()
            before_lines = [
                line for line in lines if line.startswith(f"成功: {before_url} -> ")
            ]
            failure_lines = [
                line for line in lines if line.startswith(f"失败: {missing_url} — ")
            ]
            after_lines = [
                line for line in lines if line.startswith(f"成功: {after_url} -> ")
            ]
            if len(before_lines) != 1:
                raise AssertionError(
                    f"CLI 未输出成功页面的中文逐项结果：{before_lines}"
                )
            if len(failure_lines) != 1 or "404" not in failure_lines[0]:
                raise AssertionError(
                    f"CLI 未输出 404 页面的中文逐项失败结果：{failure_lines}"
                )
            if len(after_lines) != 1:
                raise AssertionError(
                    f"404 后 CLI 未继续输出成功页面结果：{after_lines}"
                )
            if not (
                lines.index(before_lines[0])
                < lines.index(failure_lines[0])
                < lines.index(after_lines[0])
            ):
                raise AssertionError("CLI 输出顺序未体现 404 后继续处理")
            if result.returncode != 1:
                raise RuntimeError(f"批量 PDF CLI 退出码为 {result.returncode}，预期为 1")

            pdf_paths = []
            for success_line in (before_lines[0], after_lines[0]):
                pdf_path = Path(success_line.split(" -> ", 1)[1])
                if not pdf_path.is_absolute():
                    pdf_path = (ROOT / pdf_path).resolve()
                if pdf_path.suffix.lower() != ".pdf":
                    raise AssertionError(f"成功结果未指向 PDF 文件：{pdf_path}")
                if not pdf_path.is_file() or not pdf_path.read_bytes().startswith(b"%PDF-"):
                    raise AssertionError(f"没有生成有效 PDF 文件：{pdf_path}")
                pdf_paths.append(pdf_path)

            print(
                f"冒烟测试通过：CLI 退出码 {result.returncode}，成功/404/后续成功结果均已逐项输出，"
                f"并生成 {len(pdf_paths)} 个有效 PDF。"
            )
            return 0
        finally:
            server.shutdown()
            server.server_close()
            worker.join(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
