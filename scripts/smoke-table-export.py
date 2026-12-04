#!/usr/bin/env python3
"""Exercise table-export against a three-page site in real Chromium."""

from __future__ import annotations

import csv
import functools
import http.server
import json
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
        with tempfile.TemporaryDirectory(
            prefix="browser-pilot-table-export-"
        ) as output_dir:
            temporary_root = Path(output_dir)
            profile_path = temporary_root / "profile"
            environment = os.environ.copy()
            environment.setdefault(
                "UV_PROJECT_ENVIRONMENT", str(Path(tempfile.gettempdir()) / "venv")
            )

            def invoke(
                output_path: Path, answer: str, *options: str
            ) -> subprocess.CompletedProcess[str]:
                return subprocess.run(
                    [
                        "uv",
                        "run",
                        "browser-pilot",
                        "table-export",
                        url,
                        "--out",
                        str(output_path),
                        "--headless",
                        "--profile",
                        str(profile_path),
                        *options,
                    ],
                    cwd=PROJECT_ROOT,
                    check=False,
                    input=answer,
                    capture_output=True,
                    text=True,
                    env=environment,
                    timeout=120,
                )

            json_path = temporary_root / "products.json"
            result = invoke(json_path, "2\n", "--max-pages", "1")
            if result.returncode:
                raise RuntimeError(
                    "single-page JSON table-export failed\n"
                    f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
                )
            if "Table 2 — Products" not in result.stdout:
                raise AssertionError("table preview did not include its caption")
            json_rows = json.loads(json_path.read_text(encoding="utf-8"))
            if json_rows != [
                dict(zip(EXPECTED_HEADERS, EXPECTED_ROWS[0])),
                dict(zip(EXPECTED_HEADERS, EXPECTED_ROWS[1])),
            ]:
                raise AssertionError(f"Unexpected single-page JSON rows: {json_rows!r}")
            json_manifest = json_path.with_suffix(".summary.md").read_text(
                encoding="utf-8"
            )
            if (
                "1 pages visited" not in json_manifest
                or "2 rows exported" not in json_manifest
            ):
                raise AssertionError("single-page manifest has incorrect counts")

            output_path = temporary_root / "products.csv"
            result = invoke(
                output_path,
                "2\n",
                "--next-selector",
                "#next-page",
                "--max-pages",
                "3",
            )
            if result.returncode:
                raise RuntimeError(
                    "paginated CSV table-export failed\n"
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
            summary = summary_path.read_text(encoding="utf-8")
            if not all(f"page-{page}.html" in summary for page in (1, 2, 3)):
                raise AssertionError(
                    "source manifest does not identify every visited page"
                )
            if "3 pages visited" not in summary or "6 rows exported" not in summary:
                raise AssertionError("source manifest has incorrect page or row counts")

            capped_path = temporary_root / "capped.csv"
            result = invoke(
                capped_path,
                "2\n",
                "--next-selector",
                "#next-page",
                "--max-pages",
                "2",
            )
            if result.returncode:
                raise RuntimeError(
                    "two-page CSV table-export failed\n"
                    f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
                )
            with capped_path.open(encoding="utf-8", newline="") as csv_file:
                capped_rows = list(csv.reader(csv_file))
            if capped_rows != [EXPECTED_HEADERS, *EXPECTED_ROWS[:4]]:
                raise AssertionError(
                    f"--max-pages did not cap the export at two pages: {capped_rows!r}"
                )
            capped_summary = capped_path.with_suffix(".summary.md").read_text(
                encoding="utf-8"
            )
            if (
                "2 pages visited" not in capped_summary
                or "4 rows exported" not in capped_summary
                or "page-1.html" not in capped_summary
                or "page-2.html" not in capped_summary
                or "page-3.html" in capped_summary
            ):
                raise AssertionError(
                    "two-page manifest has incorrect sources or counts"
                )

            csv_text = output_path.read_text(encoding="utf-8")
            if '"Blue, glazed bowl"' not in csv_text:
                raise AssertionError("CSV did not quote a field containing a comma")
            if '"Rimmed ""quote"" mug"' not in csv_text:
                raise AssertionError("CSV did not escape embedded double quotes")

            layout_path = temporary_root / "layout.csv"
            result = invoke(layout_path, "3\n", "--max-pages", "1")
            if result.returncode:
                raise RuntimeError(
                    "spanned-table CSV export failed\n"
                    f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
                )
            with layout_path.open(encoding="utf-8", newline="") as csv_file:
                layout_rows = list(csv.reader(csv_file))
            expected_layout = [
                ["Region", "Quarter 1 / Actual", "Quarter 1 / Plan"],
                ["North region", "10", "12"],
                ["North region", "Shared total", "Shared total"],
            ]
            if layout_rows != expected_layout:
                raise AssertionError(
                    f"Row/column span expansion failed: {layout_rows!r}"
                )

            print(
                "Table export smoke passed: JSON, paginated CSV, and row/column spans."
            )
            return 0
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
