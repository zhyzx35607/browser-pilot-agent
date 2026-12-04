"""Exercise inspect-form and fill-form with the local authenticated example."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from urllib.request import urlopen

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from examples.form_fill.server import FormHandler, FormServer


DATA_PATH = PROJECT_ROOT / "examples" / "form_fill" / "sample.json"
EXPECTED_FIELDS = {
    "Full name",
    "Email",
    "Project type",
    "Priority",
    "Send me progress updates",
    "Details",
}


def run_cli(command: list[str], *, environment: dict[str, str], input_text: str = "") -> str:
    result = subprocess.run(
        command,
        cwd=PROJECT_ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=90,
        env=environment,
        input=input_text,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"Browser Pilot command failed with exit {result.returncode}:\n"
            f"{result.stdout}{result.stderr}"
        )
    return result.stdout


def main() -> None:
    temporary_root = Path(os.environ.get("TMPDIR", tempfile.gettempdir()))
    environment = os.environ.copy()
    environment.setdefault("UV_PROJECT_ENVIRONMENT", str(temporary_root / "venv"))
    headed_wrapper: list[str] = []
    if not environment.get("DISPLAY"):
        xvfb_run = shutil.which("xvfb-run")
        if xvfb_run is None:
            raise RuntimeError("fill-form smoke requires a display or xvfb-run")
        headed_wrapper = [xvfb_run, "-a"]

    server = FormServer(("127.0.0.1", 0), FormHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_port}"
    try:
        with tempfile.TemporaryDirectory(
            prefix="browser-pilot-form-fill-", dir=temporary_root
        ) as temporary_directory:
            output_dir = Path(temporary_directory)
            profile = output_dir / "profile"
            values_path = output_dir / "values.json"
            artifacts = output_dir / "artifacts"

            inspect_output = run_cli(
                headed_wrapper
                + [
                    "uv",
                    "run",
                    "browser-pilot",
                    "inspect-form",
                    f"{base_url}/session/start",
                    "--output",
                    str(values_path),
                    "--profile",
                    str(profile),
                    "--headed",
                ],
                environment=environment,
            )
            template = json.loads(values_path.read_text(encoding="utf-8"))
            if set(template) != EXPECTED_FIELDS:
                raise RuntimeError(f"inspect-form found unexpected fields: {template}")
            if "Project type (select)" not in inspect_output:
                raise RuntimeError(f"inspect-form did not list the select field:\n{inspect_output}")

            fill_output = run_cli(
                headed_wrapper
                + [
                    "uv",
                    "run",
                    "browser-pilot",
                    "fill-form",
                    f"{base_url}/",
                    "--values",
                    str(DATA_PATH),
                    "--review",
                    "--profile",
                    str(profile),
                    "--out",
                    str(artifacts),
                ],
                environment=environment,
                input_text="\n",
            )
            expected_output = (
                "Taylor Example",
                "taylor@example.test",
                "Research",
                "High",
                "True",
                "Form was not submitted.",
            )
            if any(value not in fill_output for value in expected_output):
                raise RuntimeError(f"fill-form output did not show the expected review:\n{fill_output}")

            screenshot = artifacts / "form-fill.png"
            if not screenshot.is_file() or not screenshot.read_bytes().startswith(
                b"\x89PNG\r\n\x1a\n"
            ):
                raise RuntimeError(f"Expected a form review screenshot at {screenshot}")
            with urlopen(f"{base_url}/status.json", timeout=5) as response:
                status = json.load(response)
            if status != {"submission_count": 0} or server.submission_count != 0:
                raise RuntimeError(f"Review flow submitted the form: {status}")

            print("Form-fill smoke passed with the local authenticated form.")
            print("inspect-form generated the template and fill-form showed all sample values.")
            print("The browser reused its profile and the submission count remained zero.")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


if __name__ == "__main__":
    main()
