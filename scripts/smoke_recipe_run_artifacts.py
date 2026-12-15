#!/usr/bin/env python3
"""Exercise recipe replay artifacts and the saved-run viewing commands."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parents[1]
RECIPE_NAME = "smoke-run-artifacts"
SCREENSHOT_NAME = "fixture-capture.png"


class QuietFixtureHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args: object, directory: str, **kwargs: object) -> None:
        super().__init__(*args, directory=directory, **kwargs)

    def log_message(self, format: str, *args: object) -> None:
        del format, args


class FixtureServer(ThreadingHTTPServer):
    """Serve the local page used by the real Playwright recipe replay."""


def run_cli(
    *arguments: str,
    open_uri_path: Path | None = None,
    browser_stub_dir: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    project_path = str(ROOT)
    python_paths = [str(browser_stub_dir)] if browser_stub_dir is not None else []
    python_paths.append(project_path)
    existing_python_path = environment.get("PYTHONPATH")
    if existing_python_path:
        python_paths.append(existing_python_path)
    environment["PYTHONPATH"] = os.pathsep.join(python_paths)
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    if open_uri_path is not None:
        environment["BROWSER_PILOT_SMOKE_OPEN_URI"] = str(open_uri_path)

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


def require_success(
    result: subprocess.CompletedProcess[str], operation: str
) -> None:
    if result.returncode:
        raise RuntimeError(
            f"recipe {operation} failed with exit code {result.returncode}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )


def create_open_stub(directory: Path) -> None:
    directory.mkdir()
    (directory / "sitecustomize.py").write_text(
        "import os\n"
        "import webbrowser\n"
        "from pathlib import Path\n"
        "\n"
        "def record_open(url, *args, **kwargs):\n"
        "    marker = os.environ.get('BROWSER_PILOT_SMOKE_OPEN_URI')\n"
        "    if marker:\n"
        "        Path(marker).write_text(url, encoding='utf-8')\n"
        "    return True\n"
        "\n"
        "webbrowser.open = record_open\n",
        encoding="utf-8",
    )


def write_fixture(workspace: Path) -> tuple[Path, Path]:
    fixture_dir = workspace / "fixture"
    fixture_dir.mkdir()
    page_path = fixture_dir / "index.html"
    page_path.write_text(
        "<!doctype html><html lang='en'><meta charset='utf-8'>"
        "<title>Recipe artifact fixture</title>"
        "<main><h1 id='ready'>Run artifacts are ready</h1></main></html>",
        encoding="utf-8",
    )

    recipe_path = workspace / "recipe.yaml"
    recipe_path.write_text(
        "name: smoke-run-artifacts\n"
        "steps:\n"
        "  - navigate:\n"
        "      url: '{{url}}'\n"
        "  - wait-for:\n"
        "      selector: '#ready'\n"
        "      state: visible\n"
        "  - assert:\n"
        "      selector: '#ready'\n"
        "      text: Run artifacts are ready\n"
        "  - screenshot:\n"
        "      name: fixture-capture\n"
        "      full_page: true\n",
        encoding="utf-8",
    )
    return fixture_dir, recipe_path


def verify_replay(
    result: subprocess.CompletedProcess[str], output_dir: Path
) -> tuple[str, dict[str, object]]:
    require_success(result, "replay")
    if "任务配方已完成" not in result.stdout:
        raise RuntimeError(f"CLI did not report recipe completion:\n{result.stdout}")
    for expected in (
        "第 1 步",
        "第 2 步",
        "第 3 步",
        "第 4 步",
        f"执行报告：{output_dir / 'report.md'}",
    ):
        if expected not in result.stdout:
            raise RuntimeError(f"recipe output is missing {expected!r}:\n{result.stdout}")

    record_paths = list((output_dir / "runs").glob("*/run.json"))
    if len(record_paths) != 1:
        raise RuntimeError(
            f"expected one persisted run record, found {len(record_paths)}"
        )
    record_path = record_paths[0]
    record = json.loads(record_path.read_text(encoding="utf-8"))
    if not isinstance(record, dict):
        raise RuntimeError("persisted run record is not a JSON object")
    run_id = str(record.get("run_id", ""))
    if not run_id or record_path.parent.name != run_id:
        raise RuntimeError(f"persisted run record has an invalid run ID: {record_path}")
    if record.get("recipe") != RECIPE_NAME or record.get("status") != "success":
        raise RuntimeError(f"unexpected persisted run record: {record}")

    steps = record.get("steps")
    if not isinstance(steps, list) or [
        step.get("action") for step in steps if isinstance(step, dict)
    ] != ["navigate", "wait-for", "assert", "screenshot"]:
        raise RuntimeError(f"unexpected recipe step results: {steps}")
    if any(not isinstance(step, dict) or step.get("status") != "success" for step in steps):
        raise RuntimeError(f"not every recipe step succeeded: {steps}")

    screenshot_path = output_dir / SCREENSHOT_NAME
    if not screenshot_path.is_file():
        raise RuntimeError(f"recipe screenshot is missing: {screenshot_path}")
    if not screenshot_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"):
        raise RuntimeError(f"recipe screenshot is not a PNG: {screenshot_path}")

    report_path = output_dir / "report.md"
    if not report_path.is_file():
        raise RuntimeError(f"recipe report is missing: {report_path}")
    report = report_path.read_text(encoding="utf-8")
    for expected in (
        f"# Browser Pilot run: {RECIPE_NAME}",
        "3. Asserted text of #ready is 'Run artifacts are ready'",
        f"[{SCREENSHOT_NAME}]({SCREENSHOT_NAME})",
    ):
        if expected not in report:
            raise RuntimeError(f"recipe report is missing {expected!r}")

    return run_id, record


def verify_history(
    run_id: str,
    expected_record: dict[str, object],
    profile: Path,
    browser_stub_dir: Path,
    open_uri_path: Path,
) -> Path:
    listed = run_cli("recipe", "history", "list", "--profile", str(profile))
    require_success(listed, "history list")
    matching_lines = [line for line in listed.stdout.splitlines() if run_id in line]
    if len(matching_lines) != 1 or RECIPE_NAME not in matching_lines[0]:
        raise RuntimeError(f"history list did not contain this run:\n{listed.stdout}")

    shown = run_cli(
        "recipe", "history", "show", run_id, "--json", "--profile", str(profile)
    )
    require_success(shown, "history show")
    history_record = json.loads(shown.stdout)
    if history_record.get("run_id") != run_id:
        raise RuntimeError(f"history show returned an unexpected record: {history_record}")
    if history_record.get("status") != "success" or history_record.get("steps") != expected_record.get("steps"):
        raise RuntimeError(f"history show did not preserve successful step results: {history_record}")

    opened = run_cli(
        "recipe", "history", "open", run_id, "--profile", str(profile),
        browser_stub_dir=browser_stub_dir,
        open_uri_path=open_uri_path,
    )
    require_success(opened, "history open")
    if not open_uri_path.is_file():
        raise RuntimeError(
            f"history open did not invoke the browser viewing entry:\n{opened.stdout}"
        )
    opened_uri = open_uri_path.read_text(encoding="utf-8").strip()
    parsed_uri = urlsplit(opened_uri)
    if parsed_uri.scheme != "file":
        raise RuntimeError(f"history open returned a non-file URI: {opened_uri}")
    report_path = Path(unquote(parsed_uri.path)).resolve()
    if report_path.suffix.lower() != ".md" or not report_path.is_file():
        raise RuntimeError(f"history open did not resolve to a generated Markdown report: {report_path}")
    report = report_path.read_text(encoding="utf-8")
    if f"# Browser Pilot run: {RECIPE_NAME}" not in report:
        raise RuntimeError(f"history open resolved to the wrong report: {report_path}")
    if str(report_path) not in opened.stdout:
        raise RuntimeError(f"history open output did not show its report path:\n{opened.stdout}")
    return report_path


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="browser-pilot-run-artifacts-") as temporary:
        workspace = Path(temporary)
        fixture_dir, recipe_path = write_fixture(workspace)
        output_dir = workspace / "results"
        profile = workspace / "profile"
        browser_stub_dir = workspace / "browser-stub"
        open_uri_path = workspace / "opened-uri.txt"
        create_open_stub(browser_stub_dir)

        server = FixtureServer(
            ("127.0.0.1", 0),
            lambda *args, **kwargs: QuietFixtureHandler(
                *args, directory=str(fixture_dir), **kwargs
            ),
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            page_url = f"http://127.0.0.1:{server.server_port}/index.html"
            replay = run_cli(
                "recipe", "replay", str(recipe_path),
                "--url", page_url,
                "--out", str(output_dir),
                "--profile", str(profile),
            )
            run_id, record = verify_replay(replay, output_dir)
            opened_report = verify_history(
                run_id,
                record,
                profile,
                browser_stub_dir,
                open_uri_path,
            )
            print("Recipe run-artifacts smoke test passed.")
            print(f"Verified run {run_id}, screenshot, report, and history viewing entry.")
            print(f"History opened {opened_report}.")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
