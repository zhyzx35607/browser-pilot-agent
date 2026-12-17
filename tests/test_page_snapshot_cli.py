from __future__ import annotations

import functools
import http.server
import subprocess
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]


class SnapshotHandler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/start":
            self.send_response(302)
            self.send_header("Location", "/snapshot.html?redirected=1")
            self.end_headers()
            return
        super().do_GET()

    def log_message(self, format: str, *args: object) -> None:
        pass


@contextmanager
def serve_snapshot(directory: Path) -> Iterator[tuple[str, str]]:
    handler = functools.partial(SnapshotHandler, directory=str(directory))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        yield f"{origin}/start", f"{origin}/snapshot.html?redirected=1"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_page_snapshot_cli_saves_png_and_markdown_report(tmp_path: Path) -> None:
    web_root = tmp_path / "site"
    web_root.mkdir()
    (web_root / "snapshot.html").write_text(
        "<!doctype html><html lang='zh-CN'><meta charset='utf-8'>"
        "<title>页面快照烟测</title><main><h1>页面快照烟测</h1>"
        "<p>本地页面已成功加载。</p></main></html>",
        encoding="utf-8",
    )
    output_path = tmp_path / "snapshots" / "page.png"
    report_path = output_path.with_suffix(".md")
    profile_path = tmp_path / "browser-profile"

    with serve_snapshot(web_root) as (url, final_url):
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "browser_pilot.cli",
                "page-snapshot",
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
    assert output_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    report = report_path.read_text(encoding="utf-8")
    assert "页面快照烟测" in report
    assert final_url in report
    assert "加载结果：加载成功（HTTP 200）" in report
