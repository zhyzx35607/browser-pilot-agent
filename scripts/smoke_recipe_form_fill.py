#!/usr/bin/env python3
"""Exercise recipe form filling against a local page in a real browser."""

from __future__ import annotations

import os
import json
import subprocess
import sys
import tempfile
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_DIR = ROOT / "examples" / "recipe_form_fill"
RECIPE_PATH = EXAMPLE_DIR / "form_fill.yaml"
DEFAULT_BROWSER_PATH = Path("/root/.cache/ms-playwright")
CONTACT_NAME = "林晓雨"
REQUEST_DETAILS = "请确认申请信息，并在检查后手动提交。"


class FixtureServer(ThreadingHTTPServer):
    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), FixtureHandler)
        self.submission_count = 0


class FixtureHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, directory=str(EXAMPLE_DIR), **kwargs)

    def do_POST(self) -> None:
        server = self.server
        if isinstance(server, FixtureServer):
            server.submission_count += 1
        self.rfile.read(int(self.headers.get("Content-Length", "0")))
        self.send_response(204)
        self.end_headers()

    def log_message(self, format: str, *args: object) -> None:
        del format, args


def run_cli(profile: Path, output: Path, url: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PLAYWRIGHT_BROWSERS_PATH"] = environment.get(
        "PLAYWRIGHT_BROWSERS_PATH"
    ) or str(DEFAULT_BROWSER_PATH)
    python_path = environment.get("PYTHONPATH")
    environment["PYTHONPATH"] = (
        str(ROOT)
        if not python_path
        else os.pathsep.join((str(ROOT), python_path))
    )
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "browser_pilot.cli",
            "recipe",
            "replay",
            str(RECIPE_PATH),
            "--url",
            url,
            "--param",
            f"contact_name={CONTACT_NAME}",
            "--param",
            f"request_details={REQUEST_DETAILS}",
            "--profile",
            str(profile),
            "--out",
            str(output),
        ],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=120,
    )


def main() -> int:
    temporary_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
    with tempfile.TemporaryDirectory(
        prefix="browser-pilot-recipe-form-fill-", dir=temporary_parent
    ) as temporary:
        workspace = Path(temporary)
        server = FixtureServer()
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            result = run_cli(
                profile=workspace / "profile",
                output=workspace / "output",
                url=f"http://127.0.0.1:{server.server_port}/form.html",
            )
            if result.returncode:
                raise RuntimeError(
                    f"recipe replay failed with exit code {result.returncode}\n"
                    f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
                )
            if server.submission_count:
                raise RuntimeError(
                    f"form was submitted {server.submission_count} time(s)"
                )
            run_records = list((workspace / "output" / "runs").glob("*/run.json"))
            if len(run_records) != 1:
                raise RuntimeError(
                    f"expected one recipe run record, found {len(run_records)}"
                )
            record = json.loads(run_records[0].read_text(encoding="utf-8"))
            if record.get("status") != "success" or any(
                step.get("status") != "success" for step in record.get("steps", [])
            ):
                raise RuntimeError(f"recipe run did not complete successfully: {record}")
            print(result.stdout, end="")
            print("通过：真实 CLI 已按标签和 CSS 选择器填写本地表单，且未提交。")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
