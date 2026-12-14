#!/usr/bin/env python3
"""Run the checked-in recipe against its local example page with Chromium."""

from __future__ import annotations

import csv
import html
import json
import os
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs


ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_DIR = ROOT / "examples" / "recipe_replay"
RECIPE_PATH = EXAMPLE_DIR / "application.yaml"
RECIPE_NAME = "smoke-recipe-replay"
EXPECTED_SUBMISSION = {
    "name": "Recipe Smoke Applicant",
    "email": "recipe-smoke@example.test",
    "plan": "team",
    "details": "A real Browser Pilot recipe replay.",
}


class FixtureServer(ThreadingHTTPServer):
    """Serve the shared example page and keep the submitted fields for assertions."""

    def __init__(self, receipt_path: Path) -> None:
        super().__init__(("127.0.0.1", 0), FixtureHandler)
        self.receipt_path = receipt_path
        self.submissions: list[dict[str, str]] = []


class FixtureHandler(SimpleHTTPRequestHandler):
    directory = str(EXAMPLE_DIR)

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, directory=str(EXAMPLE_DIR), **kwargs)

    def do_POST(self) -> None:
        if self.path != "/submit":
            self.send_error(404)
            return

        length = int(self.headers.get("Content-Length", "0"))
        values = parse_qs(self.rfile.read(length).decode("utf-8"), keep_blank_values=True)
        submission = {key: entries[-1] for key, entries in values.items()}
        server = self.server
        if not isinstance(server, FixtureServer):
            raise RuntimeError("unexpected fixture server type")
        server.submissions.append(submission)
        server.receipt_path.write_text(
            json.dumps(submission, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

        applicant_name = html.escape(submission.get("name", ""))
        body = (
            "<!doctype html><html lang='en'><meta charset='utf-8'>"
            "<title>Application received</title><main><section id='confirmation'>"
            "<h2>Application received</h2>"
            "<p id='confirmation-message'>Application received</p>"
            f"<p>Thank you, {applicant_name}.</p>"
            "</section></main></html>"
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        del format, args


def run_cli(*arguments: str) -> subprocess.CompletedProcess[str]:
    """Invoke the production CLI entry point and capture its output."""

    environment = os.environ.copy()
    project_path = str(ROOT)
    existing_python_path = environment.get("PYTHONPATH")
    environment["PYTHONPATH"] = (
        project_path
        if not existing_python_path
        else os.pathsep.join((project_path, existing_python_path))
    )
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


def require_success(result: subprocess.CompletedProcess[str], operation: str) -> None:
    if result.returncode:
        raise RuntimeError(
            f"recipe {operation} failed with exit code {result.returncode}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )


def create_and_validate_recipe(profile: Path) -> None:
    created = run_cli(
        "recipe",
        "create",
        RECIPE_NAME,
        "--file",
        str(RECIPE_PATH),
        "--profile",
        str(profile),
    )
    require_success(created, "create")

    recipe_file = profile / "recipes" / f"{RECIPE_NAME}.json"
    if not recipe_file.is_file():
        raise RuntimeError(f"created recipe was not saved: {recipe_file}")

    validated = run_cli(
        "recipe", "validate", RECIPE_NAME, "--profile", str(profile)
    )
    require_success(validated, "validate")


def verify_results(
    result: subprocess.CompletedProcess[str],
    output_dir: Path,
    receipt_path: Path,
    server: FixtureServer,
) -> None:
    require_success(result, "replay")
    if "任务配方已完成" not in result.stdout or "执行报告" not in result.stdout:
        raise RuntimeError(f"CLI output does not contain the recipe completion report:\n{result.stdout}")

    if server.submissions != [EXPECTED_SUBMISSION]:
        raise RuntimeError(f"unexpected form submission: {server.submissions}")
    if not receipt_path.is_file():
        raise RuntimeError(f"submission receipt was not written: {receipt_path}")
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    if receipt != EXPECTED_SUBMISSION:
        raise RuntimeError(f"unexpected submission receipt: {receipt}")

    expected_files = {
        "confirmation.json",
        "confirmation.csv",
        "application-ready.png",
        "application-submitted.png",
        "report.md",
    }
    missing = [name for name in expected_files if not (output_dir / name).is_file()]
    if missing:
        raise RuntimeError(f"recipe output is missing files: {', '.join(sorted(missing))}")

    extracted = json.loads((output_dir / "confirmation.json").read_text(encoding="utf-8"))
    if extracted != [{"message": "Application received"}]:
        raise RuntimeError(f"unexpected extracted JSON: {extracted}")
    with (output_dir / "confirmation.csv").open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    if rows != [{"message": "Application received"}]:
        raise RuntimeError(f"unexpected extracted CSV: {rows}")
    for screenshot_name in ("application-ready.png", "application-submitted.png"):
        if not (output_dir / screenshot_name).read_bytes().startswith(b"\x89PNG\r\n\x1a\n"):
            raise RuntimeError(f"recipe screenshot is not a PNG file: {screenshot_name}")
    report = (output_dir / "report.md").read_text(encoding="utf-8")
    if f"# Browser Pilot run: {RECIPE_NAME}" not in report:
        raise RuntimeError("recipe report has an unexpected title")


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="browser-pilot-recipe-replay-") as temporary:
        workspace = Path(temporary)
        profile = workspace / "profile"
        output_dir = workspace / "results"
        receipt_path = workspace / "submission.json"
        server = FixtureServer(receipt_path)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            create_and_validate_recipe(profile)
            base_url = f"http://127.0.0.1:{server.server_port}/index.html"
            result = run_cli(
                "recipe",
                "replay",
                RECIPE_NAME,
                "--profile",
                str(profile),
                "--url",
                base_url,
                "--param",
                f"applicant_name={EXPECTED_SUBMISSION['name']}",
                "--param",
                f"email={EXPECTED_SUBMISSION['email']}",
                "--param",
                f"plan={EXPECTED_SUBMISSION['plan']}",
                "--param",
                f"details={EXPECTED_SUBMISSION['details']}",
                "--out",
                str(output_dir),
            )
            verify_results(result, output_dir, receipt_path, server)
            print("Real CLI recipe replay smoke test passed.")
            print(f"Verified submission fields and artifacts in {output_dir}.")
            print(result.stdout.strip())
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
