from __future__ import annotations

import functools
import http.server
import shutil
import subprocess
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import sync_playwright

from browser_pilot.browser_session import open_browser_session, save_browser_session

PROJECT_ROOT = Path(__file__).resolve().parents[1]


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self) -> None:
        if (
            self.path.split("?", 1)[0] == "/article.html"
            and "reading-session=ready" not in self.headers.get("Cookie", "")
        ):
            self.send_error(403, "需要已保存的浏览器会话")
            return
        super().do_GET()

    def log_message(self, format: str, *args: object) -> None:
        pass


@contextmanager
def serve_directory(directory: Path) -> Iterator[str]:
    handler = functools.partial(QuietHandler, directory=str(directory))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/article.html?edition=smoke"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.skipif(
    shutil.which("pdftotext") is None, reason="需要 pdftotext 检查 PDF 文本"
)
def test_page_export_cli_saves_a_readable_full_page_pdf(tmp_path: Path) -> None:
    web_root = PROJECT_ROOT / "examples" / "page_export"
    output_path = tmp_path / "exports" / "网页阅读稿.pdf"
    profile_path = tmp_path / "profile"

    with serve_directory(web_root) as url:
        origin = urlsplit(url)._replace(path="", query="", fragment="").geturl()
        with sync_playwright() as playwright:
            context = open_browser_session(playwright, profile=profile_path)
            try:
                context.add_cookies(
                    [{"name": "reading-session", "value": "ready", "url": origin}]
                )
                save_browser_session(context, profile=profile_path)
            finally:
                context.close()

        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "browser_pilot.cli",
                "page-export",
                url,
                "--out",
                str(output_path),
                "--profile",
                str(profile_path),
            ],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
            timeout=120,
        )

    assert result.returncode == 0, f"{result.stdout}\n{result.stderr}"
    assert "页面标题：示例文章：网页阅读稿" in result.stdout
    assert f"来源网址：{url}" in result.stdout
    assert output_path.read_bytes().startswith(b"%PDF-")
    assert f"PDF 阅读稿：{output_path.resolve()}" in result.stdout
    extracted = subprocess.run(
        ["pdftotext", "-enc", "UTF-8", str(output_path), "-"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout
    assert "示例文章：网页阅读稿" in extracted
    assert url in extracted
    assert "第二十段：页面末尾标记：整页内容已导出。" in extracted
