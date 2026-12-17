#!/usr/bin/env python3
"""Use the page-snapshot CLI and Chromium to verify a local page capture."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
PAGE_TITLE = "Local Page Snapshot Smoke Test"


class PageHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/start":
            self.send_response(302)
            self.send_header("Location", "/final")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path != "/final":
            self.send_error(404)
            return

        body = (
            "<!doctype html><html lang='en'><meta charset='utf-8'>"
            f"<title>{PAGE_TITLE}</title>"
            "<body><h1>Snapshot smoke test</h1>"
            "<p>This page is served locally for the CLI smoke test.</p></body></html>"
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


def verify_load_result(report: str) -> None:
    load_labels = ("load", "navigation", "加载", "导航")
    success_values = (
        "success",
        "successful",
        "succeeded",
        "loaded",
        "ok",
        "成功",
        "http 200",
    )
    load_lines = [
        line.casefold()
        for line in report.splitlines()
        if any(label in line.casefold() for label in load_labels)
    ]
    if not load_lines:
        raise AssertionError("Markdown report does not include a load result")
    if not any(value in line for line in load_lines for value in success_values):
        raise AssertionError(
            "Markdown report does not indicate a successful page load: "
            + " | ".join(load_lines)
        )


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="browser-pilot-page-snapshot-") as temp:
        output_dir = Path(temp)
        screenshot = output_dir / "page.png"
        report_path = screenshot.with_suffix(".md")
        profile = output_dir / "browser-profile"

        server = ThreadingHTTPServer(("127.0.0.1", 0), PageHandler)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            port = server.server_address[1]
            start_url = f"http://127.0.0.1:{port}/start"
            final_url = f"http://127.0.0.1:{port}/final"
            command = [
                sys.executable,
                "-m",
                "browser_pilot.cli",
                "page-snapshot",
                start_url,
                "--out",
                str(screenshot),
                "--profile",
                str(profile),
            ]
            environment = os.environ.copy()
            environment["TMPDIR"] = str(output_dir)
            environment["TMP"] = str(output_dir)
            environment["TEMP"] = str(output_dir)
            print(f"Running command: {' '.join(command)}")
            result = subprocess.run(
                command,
                cwd=ROOT,
                env=environment,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
                timeout=120,
            )
            print(result.stdout, end="")
            if result.stderr:
                print(result.stderr, file=sys.stderr, end="")
            if result.returncode:
                raise RuntimeError(f"page-snapshot CLI exited with {result.returncode}")

            if not screenshot.is_file() or screenshot.stat().st_size == 0:
                raise AssertionError("CLI did not create a non-empty PNG screenshot")
            with Image.open(screenshot) as image:
                if image.format != "PNG" or image.width <= 0 or image.height <= 0:
                    raise AssertionError(
                        f"Screenshot is not a valid PNG: {image.format}, {image.size}"
                    )
                image.verify()

            if not report_path.is_file():
                raise AssertionError(f"CLI did not create its Markdown report: {report_path}")
            report = report_path.read_text(encoding="utf-8")
            for label, expected in (("title", PAGE_TITLE), ("final URL", final_url)):
                if expected not in report:
                    raise AssertionError(f"Markdown report is missing the {label}: {expected}")
            verify_load_result(report)

            print(
                "Smoke test passed: Chromium produced a PNG and the report records "
                "the title, redirected final URL, and successful load."
            )
            return 0
        finally:
            server.shutdown()
            server.server_close()
            worker.join(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
