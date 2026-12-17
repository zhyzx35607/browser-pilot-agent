from __future__ import annotations

import csv
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit

from PIL import Image
from playwright.sync_api import sync_playwright

from browser_pilot.browser_session import open_browser_session, save_browser_session


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class UrlAuditHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if path == "/ok":
            status, headers, body = (
                200,
                {"Content-Type": "text/html; charset=utf-8"},
                b"<title>Available</title>",
            )
        elif path == "/missing":
            status, headers, body = (
                404,
                {"Content-Type": "text/html; charset=utf-8"},
                b"<title>Not found</title>",
            )
        elif path == "/redirect":
            status, headers, body = 302, {"Location": "/landed"}, b""
        elif path == "/landed":
            status, headers, body = (
                200,
                {"Content-Type": "text/html; charset=utf-8"},
                b"<title>Redirect destination</title>",
            )
        elif path == "/private" and self.headers.get("Cookie") == "session=ready":
            status, headers, body = (
                200,
                {"Content-Type": "text/html; charset=utf-8"},
                b"<title>Signed in</title>",
            )
        elif path == "/private":
            status, headers, body = 401, {}, b"Sign in required"
        else:
            status, headers, body = 404, {}, b"Not found"

        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


def test_audit_urls_cli_reads_url_file_and_uses_saved_session(tmp_path: Path) -> None:
    server = HTTPServer(("127.0.0.1", 0), UrlAuditHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = f"http://127.0.0.1:{server.server_port}"
    profile = tmp_path / "profile"
    urls_file = tmp_path / "urls.txt"
    urls_file.write_text(
        f"\n# pages to audit\n{origin}/missing\n{origin}/redirect\n{origin}/private\n",
        encoding="utf-8",
    )
    csv_path = tmp_path / "reports" / "audit.csv"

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
                "audit-urls",
                f"{origin}/ok",
                "--urls-file",
                str(urls_file),
                "--csv",
                str(csv_path),
                "--profile",
                str(profile),
                "--timeout",
                "10000",
            ],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            timeout=120,
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join()

    assert result.returncode == 0, result.stdout + result.stderr
    assert (profile / "storage-state.json").is_file()
    with csv_path.open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))

    assert list(rows[0]) == [
        "url",
        "status",
        "http_status",
        "final_url",
        "title",
        "error",
        "duration_ms",
        "screenshot_path",
        "screenshot_error",
    ]
    assert [row["url"] for row in rows] == [
        f"{origin}/ok",
        f"{origin}/missing",
        f"{origin}/redirect",
        f"{origin}/private",
    ]
    assert [(row["status"], row["http_status"]) for row in rows] == [
        ("正常", "200"),
        ("失败", "404"),
        ("正常", "200"),
        ("正常", "200"),
    ]
    assert rows[0]["title"] == "Available"
    assert rows[1]["title"] == "Not found"
    assert rows[1]["error"] == "HTTP 404"
    assert rows[2]["final_url"] == f"{origin}/landed"
    assert rows[2]["title"] == "Redirect destination"
    assert rows[3]["title"] == "Signed in"
    assert all(row["screenshot_path"] == "" for row in rows)
    assert all(row["screenshot_error"] == "" for row in rows)
    assert all(row["duration_ms"].isdigit() for row in rows)
    assert f"{origin}/missing" in result.stdout
    missing_line = next(
        line for line in result.stdout.splitlines() if f"{origin}/missing" in line
    )
    assert "HTTP 404" in missing_line
    assert "加载耗时：" in missing_line
    assert "失败原因：HTTP 404" in missing_line
    assert "检查完成：4 个网址，正常 3 个，失败 1 个。" in result.stdout
    assert f"CSV 报告：{csv_path}" in result.stdout


def test_audit_urls_cli_saves_screenshots_for_successful_pages(
    tmp_path: Path,
) -> None:
    server = HTTPServer(("127.0.0.1", 0), UrlAuditHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = f"http://127.0.0.1:{server.server_port}"
    csv_path = tmp_path / "reports" / "audit.csv"
    screenshot_dir = tmp_path / "screenshots"

    try:
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "browser_pilot.cli",
                "audit-urls",
                f"{origin}/ok",
                f"{origin}/missing",
                "--csv",
                str(csv_path),
                "--screenshot-dir",
                str(screenshot_dir),
            ],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            timeout=120,
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join()

    assert result.returncode == 0, result.stdout + result.stderr
    with csv_path.open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))

    successful_screenshot = screenshot_dir / "0001.png"
    assert rows[0]["status"] == "正常"
    assert rows[0]["screenshot_path"] == str(successful_screenshot.resolve())
    assert rows[0]["screenshot_error"] == ""
    assert successful_screenshot.is_file()
    with Image.open(successful_screenshot) as image:
        assert image.format == "PNG"
        assert image.width > 0
        assert image.height > 0

    assert rows[1]["status"] == "失败"
    assert rows[1]["error"] == "HTTP 404"
    assert rows[1]["screenshot_path"] == ""
    assert rows[1]["screenshot_error"] == "HTTP 404，未截图"
    assert not (screenshot_dir / "0002.png").exists()
    assert f"截图：{successful_screenshot.resolve()}" in result.stdout
    missing_line = next(line for line in result.stdout.splitlines() if f"{origin}/missing" in line)
    assert "未截图原因：HTTP 404，未截图" in missing_line


def test_audit_urls_help_example_is_well_formed() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "browser_pilot.cli", "audit-urls", "--help"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )

    help_text = " ".join(result.stdout.split())
    assert "--csv results/url-audit.csv --profile ./browser-profile" in help_text
