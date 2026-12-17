from __future__ import annotations

import functools
import http.server
import subprocess
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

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


def test_page_pdfs_cli_exports_pages_and_continues_after_http_failure(
    tmp_path: Path,
) -> None:
    web_root = tmp_path / "site"
    web_root.mkdir()
    (web_root / "first.html").write_text(
        "<!doctype html><html><meta charset='utf-8'>"
        "<title>第一页</title><main><h1>第一页 PDF</h1></main></html>",
        encoding="utf-8",
    )
    (web_root / "later.html").write_text(
        "<!doctype html><html><meta charset='utf-8'>"
        "<title>后续页面</title><main><h1>后续页面 PDF</h1></main></html>",
        encoding="utf-8",
    )
    urls_file = tmp_path / "urls.txt"
    output_dir = tmp_path / "pdfs"
    profile_dir = tmp_path / "profile"

    with serve_directory(web_root) as origin:
        first_url = f"{origin}/first.html"
        failure_url = f"{origin}/missing.html"
        later_url = f"{origin}/later.html"
        urls_file.write_text(
            f"{first_url}\n{failure_url}\n{later_url}\n", encoding="utf-8"
        )

        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "browser_pilot.cli",
                "page-pdfs",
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
        line == f"成功: {first_url} -> {(output_dir / '0001.pdf').resolve()}"
        for line in output_lines
    ), f"{result.stdout}\n{result.stderr}"
    assert any(
        line == f"失败: {failure_url} — 网页返回 HTTP 404"
        for line in output_lines
    ), f"{result.stdout}\n{result.stderr}"
    assert any(
        line == f"成功: {later_url} -> {(output_dir / '0003.pdf').resolve()}"
        for line in output_lines
    ), f"{result.stdout}\n{result.stderr}"

    first_pdf = output_dir / "0001.pdf"
    later_pdf = output_dir / "0003.pdf"
    assert first_pdf.is_file()
    assert first_pdf.read_bytes().startswith(b"%PDF-")
    assert later_pdf.is_file()
    assert later_pdf.read_bytes().startswith(b"%PDF-")
    assert not (output_dir / "0002.pdf").exists()
    assert sorted(path.name for path in output_dir.glob("*.pdf")) == [
        "0001.pdf",
        "0003.pdf",
    ]
