#!/usr/bin/env python3
"""Exercise table-export against a three-page site in real Chromium."""

from __future__ import annotations

import csv
import functools
import http.server
import os
import subprocess
import tempfile
import threading
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
FIXTURE_ROOT = PROJECT_ROOT / "examples" / "table_export"
EXPECTED_HEADERS = ["Product", "Category", "Price", "SKU"]
EXPECTED_ROWS = [
    ["Amber mug", "Kitchen", "12.50", "MUG-001"],
    ["Linen towel", "Textiles", "18.00", "TOWEL-002"],
    ["Birch tray", "Kitchen", "24.00", "TRAY-003"],
    ["Ceramic bowl", "Kitchen", "16.75", "BOWL-004"],
    ["Blue, glazed bowl", "Kitchen", "21.00", "BOWL-005"],
    ['Rimmed "quote" mug', "Kitchen", "14.25", "MUG-006"],
]


class QuietRequestHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass


def main() -> int:
    handler = functools.partial(QuietRequestHandler, directory=str(FIXTURE_ROOT))
    server = http.server.ThreadingHTTPServer(("localhost", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        url = f"http://localhost:{port}/page-1.html"
        with tempfile.TemporaryDirectory(prefix="browser-pilot-table-export-") as output_dir:
            output_path = Path(output_dir) / "products.csv"
            environment = os.environ.copy()
            environment.setdefault(
                "UV_PROJECT_ENVIRONMENT", str(Path(tempfile.gettempdir()) / "venv")
            )
            result = subprocess.run(
                [
                    "uv",
                    "run",
                    "browser-pilot",
                    "table-export",
                    url,
                    "--out",
                    str(output_path),
                    "--next",
                    "#next-page",
                    "--pages",
                    "3",
                    "--headless",
                ],
                cwd=PROJECT_ROOT,
                check=False,
                input="2\n",
                capture_output=True,
                text=True,
                env=environment,
                timeout=120,
            )
            if result.returncode:
                raise RuntimeError(
                    "table-export CLI failed\n"
                    f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
                )
            if not output_path.is_file() or output_path.stat().st_size == 0:
                raise AssertionError("table-export did not create a non-empty CSV")

            with output_path.open(encoding="utf-8", newline="") as csv_file:
                reader = csv.reader(csv_file)
                headers = next(reader)
                rows = list(reader)
            if headers != EXPECTED_HEADERS:
                raise AssertionError(f"Unexpected CSV headers: {headers!r}")
            if rows != EXPECTED_ROWS:
                raise AssertionError(f"Unexpected CSV rows: {rows!r}")

            summary_path = output_path.with_suffix(".summary.md")
            if not summary_path.is_file():
                raise AssertionError("table-export did not create its source summary")
            summary = summary_path.read_text(encoding="utf-8")
            if "page-1.html" not in summary:
                raise AssertionError("source summary does not identify the first page")
            if "3 pages visited" not in summary or "6 rows" not in summary:
                raise AssertionError("source summary has incorrect page or row counts")

            csv_text = output_path.read_text(encoding="utf-8")
            if '"Blue, glazed bowl"' not in csv_text:
                raise AssertionError("CSV did not quote a field containing a comma")
            if '"Rimmed ""quote"" mug"' not in csv_text:
                raise AssertionError("CSV did not escape embedded double quotes")
            print("Table export smoke passed: 4 headers, 6 ordered rows, 3 pages.")
            return 0
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
