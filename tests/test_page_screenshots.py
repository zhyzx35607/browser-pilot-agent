from __future__ import annotations

import functools
import http.server
import subprocess
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from PIL import Image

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
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_page_screenshots_cli_captures_valid_urls_and_reports_failures(
    tmp_path: Path,
) -> None:
    web_root = tmp_path / "site"
    web_root.mkdir()
    (web_root / "page.html").write_text(
        "<!doctype html><html><meta charset='utf-8'>"
        "<title>本地截图页面</title><main><h1>页面截图成功</h1></main></html>",
        encoding="utf-8",
    )
    urls_file = tmp_path / "urls.txt"
    output_dir = tmp_path / "screenshots"
    profile_dir = tmp_path / "profile"

    with serve_directory(web_root) as origin:
        success_url = f"{origin}/page.html"
        failure_url = f"{origin}/missing.html"
        urls_file.write_text(
            f"\n  # 本地截图网址\n\n  {success_url}  \n"
            f"# 该地址应返回 HTTP 404\n{failure_url}\n",
            encoding="utf-8",
        )

        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "browser_pilot.cli",
                "page-screenshots",
                "--urls-file",
                str(urls_file),
                "--out",
                str(output_dir),
                "--profile",
                str(profile_dir),
            ],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
            timeout=120,
        )

    output_lines = (result.stdout + result.stderr).splitlines()
    assert result.returncode == 1, f"{result.stdout}\n{result.stderr}"
    assert any(
        line == f"成功: {success_url} -> {(output_dir / '0001.png').resolve()}"
        for line in output_lines
    ), f"{result.stdout}\n{result.stderr}"
    assert any(
        line == f"失败: {failure_url} — 网页返回 HTTP 404"
        for line in output_lines
    ), f"{result.stdout}\n{result.stderr}"

    screenshot = output_dir / "0001.png"
    assert screenshot.is_file()
    assert screenshot.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    with Image.open(screenshot) as image:
        assert image.format == "PNG"
        assert image.width > 0
        assert image.height > 0

    assert not (output_dir / "0002.png").exists()
    assert sorted(path.name for path in output_dir.glob("*.png")) == ["0001.png"]
