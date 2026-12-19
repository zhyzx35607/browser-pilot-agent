from __future__ import annotations

import csv
import socket
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

from browser_pilot.browser_session import open_browser_session, save_browser_session


class LinkCheckHandler(BaseHTTPRequestHandler):
    unavailable_url = ""

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if path == "/":
            body = f"""<!doctype html><a href="/ok">有效页面</a>
<a href="ok#section">相对地址与锚点</a>
<a href="/missing">404 页面</a><a href="/login">登录页面</a>
<a href="/proxy-auth">代理身份验证页面</a>
<a href="/forbidden">受限页面</a><a href="/rate-limit">限流页面</a>
<a href="{self.unavailable_url}">不可达页面</a>
<a href="mailto:help@example.test">邮件</a>
<a href="#home">同页有效锚点</a><a href="#missing">同页错误锚点</a>
<a href="/redirect#new">跳转锚点</a><main id="home">首页</main>
<div id="rendered-links"></div><script>
setTimeout(() => {{
  const link = document.createElement('a');
  link.href = '/requires-session'; link.textContent = '脚本渲染的登录后页面';
  document.querySelector('#rendered-links').append(link);
}}, 100);
</script>""".encode()
            status, headers = 200, {"Content-Type": "text/html; charset=utf-8"}
        elif path == "/ok":
            status, headers, body = (
                200,
                {"Content-Type": "text/html; charset=utf-8"},
                b'<main id="section">ok</main>',
            )
        elif path == "/missing":
            status, headers, body = 404, {}, b"missing"
        elif path == "/login":
            status, headers, body = 401, {"WWW-Authenticate": 'Basic realm="test"'}, b"login"
        elif path == "/proxy-auth":
            status, headers, body = 407, {"Proxy-Authenticate": 'Basic realm="test"'}, b"proxy login"
        elif path == "/forbidden":
            status, headers, body = 403, {}, b"forbidden"
        elif path == "/rate-limit":
            status, headers, body = 429, {}, b"rate limited"
        elif path == "/redirect":
            status, headers, body = 302, {"Location": "/landing#new"}, b""
        elif path == "/landing":
            status, headers, body = 200, {"Content-Type": "text/html"}, b'<main id="new">target</main>'
        elif path == "/requires-session":
            if self.headers.get("Cookie") == "session=ready":
                status, headers, body = 200, {}, b"authenticated"
            else:
                status, headers, body = 401, {}, b"login required"
        else:
            status, headers, body = 404, {}, b"not found"

        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


def _closed_local_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_check_links_cli_uses_browser_and_writes_clickable_reports(tmp_path: Path) -> None:
    dead_port = _closed_local_port()
    LinkCheckHandler.unavailable_url = f"http://127.0.0.1:{dead_port}/offline"
    server = HTTPServer(("127.0.0.1", 0), LinkCheckHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = f"http://127.0.0.1:{server.server_port}/"
    failed_source = f"http://127.0.0.1:{dead_port}/source"
    output = tmp_path / "report"
    profile = tmp_path / "profile"
    try:
        with sync_playwright() as playwright:
            context = open_browser_session(playwright, profile=profile)
            context.add_cookies(
                [{"name": "session", "value": "ready", "url": origin}]
            )
            save_browser_session(context, profile=profile)
            context.close()

        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "browser_pilot.cli",
                "check-links",
                origin,
                failed_source,
                "--out",
                str(output),
                "--profile",
                str(profile),
                "--timeout",
                "10000",
            ],
            cwd=Path(__file__).resolve().parents[2],
            capture_output=True,
            text=True,
            timeout=120,
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join()

    assert result.returncode == 0, result.stdout + result.stderr
    assert "检查完成：来源页面 2 个，链接 13 条。" in result.stdout
    html_path = output / "report.html"
    csv_path = output / "report.csv"
    assert html_path.is_file() and csv_path.is_file()
    assert (profile / "storage-state.json").is_file()
    html = html_path.read_text(encoding="utf-8")
    assert f"检查了 2 个指定来源页面" in html
    assert "共发现 13 条链接" in html
    assert f'<li><a href="{failed_source}">{failed_source}</a></li>' in html
    with csv_path.open(encoding="utf-8-sig", newline="") as file:
        rows = {row["raw_href"]: row for row in csv.DictReader(file)}

    expected = {
        "/ok": "正常",
        "ok#section": "正常",
        "/missing": "确认失效",
        "/login": "需要登录",
        "/proxy-auth": "需要登录",
        "/forbidden": "请求受限",
        "/rate-limit": "请求受限",
        "/requires-session": "正常",
        LinkCheckHandler.unavailable_url: "网络不可达",
        "mailto:help@example.test": "未检查",
        "#home": "正常",
        "#missing": "确认失效",
        "/redirect#new": "正常",
    }
    assert {href: rows[href]["status"] for href in expected} == expected
    assert rows["ok#section"]["source_url"] == origin
    assert rows["ok#section"]["link_text"] == "相对地址与锚点"
    assert rows["ok#section"]["target_url"] == origin + "ok#section"
    assert rows["ok#section"]["kind"] == "锚点"
    assert rows["/missing"]["source_url"] == origin
    assert rows["/missing"]["target_url"] == origin + "missing"
    assert rows["/redirect#new"]["source_url"] == origin
    assert rows["/redirect#new"]["target_url"] == origin + "redirect#new"
    assert rows["/redirect#new"]["link_text"] == "跳转锚点"
    redirected_final = rows["/redirect#new"]["final_url"]
    assert redirected_final == f"http://127.0.0.1:{server.server_port}/landing#new"
    assert rows["#home"]["kind"] == "锚点"
    assert rows["#missing"]["kind"] == "错误锚点"
    assert rows["/requires-session"]["link_text"] == "脚本渲染的登录后页面"
    assert f'<a href="http://127.0.0.1:{server.server_port}/missing">打开目标</a>' in html
    assert f'<a href="{origin}redirect#new">打开目标</a>' in html
    assert f'<a href="{redirected_final}">{redirected_final}</a>' in html
    assert f'<a href="{origin}">{origin}</a>' in html
    assert "相对地址与锚点" in html
    assert "ok#section" in html
