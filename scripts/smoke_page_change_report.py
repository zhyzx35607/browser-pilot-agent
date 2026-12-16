#!/usr/bin/env python3
"""Exercise page-change reports with a real recipe replay and local Chromium page."""

from __future__ import annotations

import functools
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
BEFORE_TITLE = "Smoke before title"
AFTER_TITLE = "Smoke after title"
BEFORE_TEXT = "Before page-change visible text"
AFTER_TEXT = "After page-change visible text"


class QuietFixtureHandler(SimpleHTTPRequestHandler):
    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, _format: str, *args: object) -> None:
        del args


class FixtureServer(ThreadingHTTPServer):
    """Serve the local page used by the real Browser Pilot CLI."""


def run_cli(*arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    project_path = str(ROOT)
    existing_python_path = environment.get("PYTHONPATH")
    environment["PYTHONPATH"] = (
        project_path
        if not existing_python_path
        else os.pathsep.join((project_path, existing_python_path))
    )
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run(
        [sys.executable, "-m", "browser_pilot.cli", *arguments],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=120,
    )


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def write_fixture(workspace: Path) -> tuple[Path, Path]:
    fixture_dir = workspace / "fixture"
    fixture_dir.mkdir()
    page_path = fixture_dir / "index.html"
    page_path.write_text(
        "<!doctype html><html lang='en'><meta charset='utf-8'>"
        f"<title>{BEFORE_TITLE}</title><main>"
        f"<h1 id='heading'>Before heading</h1><p id='detail'>{BEFORE_TEXT}</p>"
        "<button id='update' type='button' onclick=\""
        f"document.title='{AFTER_TITLE}';"
        "document.querySelector('#heading').textContent='After heading';"
        f"document.querySelector('#detail').textContent='{AFTER_TEXT}'"
        "\">Update page</button></main></html>",
        encoding="utf-8",
    )

    recipe_path = workspace / "page-change.yaml"
    recipe_path.write_text(
        "name: smoke-page-change-report\n"
        "steps:\n"
        "  - navigate:\n"
        "      url: '{{url}}'\n"
        "  - click:\n"
        "      selector: '#update'\n"
        "  - assert:\n"
        "      selector: '#heading'\n"
        "      text: After heading\n"
        "  - assert:\n"
        "      selector: '#detail'\n"
        f"      text: {AFTER_TEXT}\n",
        encoding="utf-8",
    )
    return fixture_dir, recipe_path


def _string_values(value: object) -> list[str]:
    if isinstance(value, dict):
        return [
            text
            for child in value.values()
            for text in _string_values(child)
        ]
    if isinstance(value, list):
        return [text for child in value for text in _string_values(child)]
    return [value] if isinstance(value, str) else []


def _side_payloads(value: object, side: str) -> list[object]:
    payloads: list[object] = []
    if isinstance(value, dict):
        for key, child in value.items():
            normalized_key = key.lower().replace("-", "_")
            if normalized_key in {side, f"{side}_state", f"{side}_page"}:
                payloads.append(child)
            payloads.extend(_side_payloads(child, side))
    elif isinstance(value, list):
        for child in value:
            payloads.extend(_side_payloads(child, side))
    return payloads


def verify_side(report: dict[str, object], side: str, title: str, text: str) -> None:
    payloads = _side_payloads(report, side)
    if not payloads:
        raise RuntimeError(f"page-change JSON has no {side!r} snapshot")
    values = [item for payload in payloads for item in _string_values(payload)]
    if title not in values or not any(text in value for value in values):
        raise RuntimeError(
            f"{side} snapshot did not contain its expected title and visible text: "
            f"title={title!r}, text={text!r}, values={values!r}"
        )


def verify_results(
    result: subprocess.CompletedProcess[str], report_dir: Path
) -> None:
    output = result.stdout + result.stderr
    if result.returncode:
        raise RuntimeError(
            f"browser-pilot recipe replay exited {result.returncode}:\n{output}"
        )
    require(str(report_dir.resolve()) in output,
            f"CLI output did not include the report directory:\n{output}")

    json_path = report_dir / "report.json"
    markdown_path = report_dir / "report.md"
    before_path = report_dir / "before.png"
    after_path = report_dir / "after.png"
    for path in (json_path, markdown_path, before_path, after_path):
        require(path.is_file() and path.stat().st_size > 0,
                f"page-change report artifact is missing or empty: {path}")

    report = json.loads(json_path.read_text(encoding="utf-8"))
    require(isinstance(report, dict), "page-change JSON is not an object")
    verify_side(report, "before", BEFORE_TITLE, BEFORE_TEXT)
    verify_side(report, "after", AFTER_TITLE, AFTER_TEXT)

    markdown = markdown_path.read_text(encoding="utf-8")
    for expected in (BEFORE_TITLE, AFTER_TITLE, BEFORE_TEXT, AFTER_TEXT):
        require(expected in markdown,
                f"page-change Markdown report is missing {expected!r}")

    png_signature = b"\x89PNG\r\n\x1a\n"
    for path in (before_path, after_path):
        require(path.read_bytes().startswith(png_signature),
                f"page-change screenshot is not a PNG: {path}")


def main() -> int:
    temporary_root = Path(os.environ.get("TMPDIR", tempfile.gettempdir()))
    with tempfile.TemporaryDirectory(
        prefix="browser-pilot-page-change-report-", dir=temporary_root
    ) as temporary:
        workspace = Path(temporary)
        fixture_dir, recipe_path = write_fixture(workspace)
        report_dir = workspace / "page-change-report"
        output_dir = workspace / "recipe-output"
        profile_dir = workspace / "profile"

        server = FixtureServer(
            ("127.0.0.1", 0),
            functools.partial(QuietFixtureHandler, directory=str(fixture_dir)),
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            page_url = f"http://127.0.0.1:{server.server_port}/index.html"
            for _ in range(50):
                try:
                    with urlopen(page_url, timeout=1) as response:
                        if response.status == 200:
                            break
                except OSError:
                    time.sleep(0.1)
            else:
                raise RuntimeError("local page-change fixture server did not start")

            result = run_cli(
                "recipe", "replay", str(recipe_path),
                "--url", page_url,
                "--out", str(output_dir),
                "--profile", str(profile_dir),
                "--page-change-report-dir", str(report_dir),
            )
            verify_results(result, report_dir)
            print("Page-change report smoke test passed with real Chromium.")
            print(f"Verified before/after state and artifacts in {report_dir}.")
            print(result.stdout.strip())
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
