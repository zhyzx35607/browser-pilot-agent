from __future__ import annotations

import csv
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit

from browser_pilot.link_check.command import run_link_check


class RedirectFragmentHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if path == "/":
            status, headers, body = 200, {}, (
                b'<a href="/redirect#old">Redirected anchor</a>'
                b'<a href="/guide#missing">Broken anchor on same target page</a>'
            )
        elif path == "/redirect":
            status, headers, body = 302, {"Location": "/guide#new"}, b""
        elif path == "/guide":
            status, headers, body = 200, {}, b'<main id="new">New anchor</main>'
        else:
            status, headers, body = 404, {}, b"not found"
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


def test_redirected_fragment_is_checked_and_reported_from_final_url(tmp_path: Path) -> None:
    server = HTTPServer(("127.0.0.1", 0), RedirectFragmentHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        origin = f"http://127.0.0.1:{server.server_port}"
        result = run_link_check(
            [origin],
            tmp_path / "report.html",
            profile=tmp_path / "profile",
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join()

    with result["csv"].open(encoding="utf-8-sig", newline="") as report:
        rows = list(csv.DictReader(report))
    redirected, broken = rows
    assert redirected["target_url"] == f"{origin}/redirect#old"
    assert redirected["final_url"] == f"{origin}/guide#new"
    assert redirected["status"] == "正常"
    assert redirected["kind"] == "锚点"
    assert redirected["detail"] == "目标页面锚点存在；已跳转至 " + redirected["final_url"]
    assert broken["target_url"] == f"{origin}/guide#missing"
    assert broken["status"] == "确认失效"
    assert broken["kind"] == "错误锚点"
    assert broken["detail"] == "最终目标页面中不存在锚点 #missing"
