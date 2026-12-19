#!/usr/bin/env python3
"""用真实 Chromium 和正式命令验证单页网页 PDF 导出。"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image, ImageChops


LINK_URL = "https://example.com/archive-target"
PRINT_MARKER = "打印样式标记：仅打印时显示"
SCREEN_MARKER = "屏幕专用标记：不应出现在 PDF 中"


class PageHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/missing":
            self._send_not_found("找不到页面")
            return
        if self.path != "/article":
            self._send_not_found("找不到页面")
            return

        body = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>PDF 导出冒烟测试</title>
<style>
  @page {{ margin: 12mm; }}
  .print-only {{ display: none; }}
  @media print {{
    .screen-only {{ display: none !important; }}
    .print-only {{ display: block !important; }}
    .background-proof {{
      height: 16mm;
      margin: 3mm 0;
      padding: 3mm;
      color: white;
      background-color: rgb(12, 34, 56) !important;
      print-color-adjust: exact;
      -webkit-print-color-adjust: exact;
    }}
    .pdf-page + .pdf-page {{ break-before: page; }}
  }}
</style></head><body>
<main>
  <section class="pdf-page">
    <p class="screen-only">{SCREEN_MARKER}</p>
    <p class="print-only">{PRINT_MARKER}</p>
    <div class="background-proof">背景图形标记</div>
    <h1>多页正文首页标记：归档文章</h1>
    <p>第一部分内容用于检查中文正文和网页打印样式是否保留。</p>
    <a href="{LINK_URL}">可点击归档链接</a>
  </section>
  <section class="pdf-page">
    <h2>第二页正文标记：操作说明</h2>
    <p>这段内容位于强制分页后的第二页，用于确认完整页面没有被截断。</p>
    <p>末页正文标记：PDF 导出完整。</p>
  </section>
</main></body></html>""".encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_not_found(self, message: str) -> None:
        body = message.encode("utf-8")
        self.send_response(404)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


def run_cli(command: list[str], *, cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    print(f"正式 CLI 命令：{shlex.join(command)}", flush=True)
    result = subprocess.run(
        command,
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=180,
    )
    if result.stdout:
        print(result.stdout, end="")
    if result.stderr:
        print(result.stderr, file=sys.stderr, end="")
    print(f"CLI 退出码：{result.returncode}", flush=True)
    return result


def require_tool(name: str) -> str:
    executable = shutil.which(name)
    if executable is None:
        raise RuntimeError(f"缺少 PDF 验证工具 {name}；请安装 Poppler 工具集")
    return executable


def main() -> int:
    cli = shutil.which("browser-pilot")
    if cli is None:
        raise RuntimeError("找不到 browser-pilot 命令；请先安装项目")
    pdfinfo = require_tool("pdfinfo")
    pdftotext = require_tool("pdftotext")
    pdftoppm = require_tool("pdftoppm")

    temp_root = os.environ.get("TMPDIR")
    if temp_root and not Path(temp_root).is_dir():
        raise RuntimeError(f"临时目录不存在：{temp_root}")
    with tempfile.TemporaryDirectory(
        prefix="网页 PDF 导出冒烟 ", dir=temp_root
    ) as temp:
        temp_dir = Path(temp)
        working_dir = temp_dir / "源码目录之外的工作目录"
        working_dir.mkdir()
        output_dir = temp_dir / "归档 输出 目录"
        output_path = output_dir / "网页 归档.pdf"
        failed_output = output_dir / "不存在页面.pdf"
        profile = temp_dir / "临时浏览器配置"

        server = ThreadingHTTPServer(("127.0.0.1", 0), PageHandler)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        env = os.environ.copy()
        base_url = f"http://127.0.0.1:{server.server_address[1]}"
        success = [
            cli,
            "page-export",
            f"{base_url}/article",
            "--out",
            str(output_path),
            "--profile",
            str(profile),
            "--landscape",
            "--background",
        ]
        failure = [
            cli,
            "page-export",
            f"{base_url}/missing",
            "--out",
            str(failed_output),
            "--profile",
            str(profile),
        ]

        try:
            result = run_cli(success, cwd=working_dir, env=env)
            if result.returncode != 0:
                raise RuntimeError("真实 Chromium 导出命令未成功")
            if not output_path.is_file() or not output_path.read_bytes().startswith(b"%PDF-"):
                raise AssertionError(f"没有生成有效 PDF：{output_path}")
            if str(output_path.resolve()) not in result.stdout:
                raise AssertionError("CLI 未报告实际 PDF 输出路径")

            info = subprocess.run(
                [pdfinfo, str(output_path)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=True,
            ).stdout
            page_match = re.search(r"^Pages:\s+(\d+)\s*$", info, re.MULTILINE)
            size_match = re.search(
                r"^Page size:\s+([\d.]+)\s+x\s+([\d.]+)\s+pts",
                info,
                re.MULTILINE,
            )
            if page_match is None or int(page_match.group(1)) < 2:
                raise AssertionError(f"PDF 未保留多页内容：{info}")
            if size_match is None or float(size_match.group(1)) <= float(size_match.group(2)):
                raise AssertionError(f"PDF 页面并非横向尺寸：{info}")
            page_width, page_height = map(float, size_match.groups())
            if not (840 <= page_width <= 845 and 593 <= page_height <= 598):
                raise AssertionError(f"PDF 页面尺寸不是 A4 横向：{info}")

            extracted = subprocess.run(
                [pdftotext, "-enc", "UTF-8", str(output_path), "-"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=True,
            ).stdout
            for marker in (
                PRINT_MARKER,
                "多页正文首页标记：归档文章",
                "第二页正文标记：操作说明",
                "末页正文标记：PDF 导出完整。",
            ):
                if marker not in extracted:
                    raise AssertionError(f"PDF 正文缺少标记：{marker}")
            if SCREEN_MARKER in extracted:
                raise AssertionError("PDF 保留了仅供屏幕显示的内容")

            urls = subprocess.run(
                [pdfinfo, "-url", str(output_path)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=True,
            ).stdout
            if LINK_URL not in urls:
                raise AssertionError(f"PDF 未保留可点击链接：{urls}")

            rendered_prefix = temp_dir / "打印背景检查"
            subprocess.run(
                [
                    pdftoppm,
                    "-f",
                    "1",
                    "-l",
                    "1",
                    "-singlefile",
                    "-scale-to",
                    "1200",
                    "-png",
                    str(output_path),
                    str(rendered_prefix),
                ],
                capture_output=True,
                check=True,
            )
            with Image.open(rendered_prefix.with_suffix(".png")) as rendered:
                red, green, blue = rendered.convert("RGB").split()
                red_matches = red.point(lambda value: 255 if value < 25 else 0)
                green_matches = green.point(
                    lambda value: 255 if 25 <= value <= 45 else 0
                )
                blue_matches = blue.point(
                    lambda value: 255 if 45 <= value <= 70 else 0
                )
                has_print_background = (
                    ImageChops.darker(
                        ImageChops.darker(red_matches, green_matches), blue_matches
                    ).getbbox()
                    is not None
                )
            if not has_print_background:
                raise AssertionError("PDF 未保留打印样式指定的背景图形")
            print(f"生成文件位置：{output_path.resolve()}", flush=True)

            failed = run_cli(failure, cwd=working_dir, env=env)
            if failed.returncode == 0:
                raise AssertionError("不存在的网页地址意外返回成功")
            if "网页返回 HTTP 404" not in failed.stderr:
                raise AssertionError(f"失败提示不是简体中文：{failed.stderr}")
            if failed_output.exists():
                raise AssertionError(f"失败时交付了 PDF 文件：{failed_output}")
            pdf_files = list(output_dir.glob("*.pdf"))
            if pdf_files != [output_path]:
                raise AssertionError(f"输出目录中出现意外 PDF：{pdf_files}")

            print(
                f"冒烟测试通过：{page_match.group(1)} 页、横向页面、打印样式、背景图形、"
                f"可点击链接与失败清理均已验证；生成文件位置：{output_path.resolve()}"
            )
            return 0
        finally:
            server.shutdown()
            server.server_close()
            worker.join(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
