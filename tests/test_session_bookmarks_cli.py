from __future__ import annotations

import re
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class BookmarkPages(BaseHTTPRequestHandler):
    visited: list[str] = []

    def do_GET(self) -> None:
        self.visited.append(self.path)
        title = "第一篇" if self.path == "/one" else "第二篇"
        body = f"<!doctype html><title>{title}</title><main>{title}</main>".encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


def _cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "browser_pilot.cli", *args],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )


def test_bookmark_cli_saves_lists_reopens_and_deletes_local_pages(tmp_path: Path) -> None:
    BookmarkPages.visited = []
    server = HTTPServer(("127.0.0.1", 0), BookmarkPages)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = f"http://127.0.0.1:{server.server_port}"
    profile = str(tmp_path / "profile")
    try:
        _cli(
            "bookmark", "save", "--url", f"{origin}/one", "--note", "先读摘要",
            "--profile", profile, "--headless",
        )
        _cli(
            "bookmark", "save", "--url", f"{origin}/two", "--note", "后续处理",
            "--profile", profile, "--headless",
        )

        listed = _cli("bookmark", "list", "--profile", profile)
        ids = re.findall(r"\b[0-9a-f]{8}\b", listed.stdout)
        assert len(ids) == 2
        assert "第一篇" in listed.stdout and "先读摘要" in listed.stdout
        assert "第二篇" in listed.stdout and "后续处理" in listed.stdout

        before_open = BookmarkPages.visited.count("/one")
        opened = _cli("bookmark", "open", ids[0], "--profile", profile, "--headless")
        assert f"{origin}/one" in opened.stdout
        assert BookmarkPages.visited.count("/one") > before_open

        _cli("bookmark", "delete", ids[0], "--profile", profile)
        remaining = _cli("bookmark", "list", "--profile", profile)
        assert ids[0] not in remaining.stdout
        assert ids[1] in remaining.stdout
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
