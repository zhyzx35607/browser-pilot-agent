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
    web_root = tmp_path / "site"
    web_root.mkdir()
    paragraphs = "\n".join(
        f'<p style="margin: 0 0 100px">第 {index} 段：用于检查整页打印的示例正文。</p>'
        for index in range(1, 31)
    )
    (web_root / "article.html").write_text(
        "<!doctype html><html><head><meta charset='utf-8'>"
        "<title>示例文章：网页阅读稿</title></head><body>"
        "<h1>示例文章：网页阅读稿</h1>"
        "<p id='session-state'></p><script>"
        "document.querySelector('#session-state').textContent = "
        "document.cookie.includes('reading-session=ready') "
        "? '现有 Playwright 会话已复用。' : '缺少 Playwright 会话。';"
        "</script>"
        f"<main>{paragraphs}<p>页面末尾标记：整页内容已导出。</p></main>"
        "</body></html>",
        encoding="utf-8",
    )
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
    assert "现有 Playwright 会话已复用。" in extracted
    assert "第 30 段：用于检查整页打印的示例正文。" in extracted
    assert "页面末尾标记：整页内容已导出。" in extracted
    assert extracted.count("\f") > 1
