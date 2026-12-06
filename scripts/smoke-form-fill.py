"""Exercise form-fill through the installed CLI against a local sample form."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_PATH = PROJECT_ROOT / "examples" / "form_fill" / "sample.json"
EXPECTED = {
    "full_name": "Taylor Example",
    "email": "taylor@example.test",
    "project_type": "research",
    "updates": "yes",
    "details": "A repeatable form filled from a small data file.",
}
FORM = b"""<!doctype html>
<html><body>
  <form action="/submit" method="post">
    <label>Full name <input name="full_name" required></label>
    <label>Email <input name="email" type="email" required></label>
    <label>Project type
      <select name="project_type" required>
        <option value="">Choose a project type</option>
        <option value="research">Research</option>
      </select>
    </label>
    <label><input name="updates" type="checkbox" value="yes"> Send me progress updates</label>
    <label>Details <textarea name="details" required></textarea></label>
  </form>
</body></html>
"""


def main() -> None:
    received: list[dict[str, str]] = []
    page = FORM

    class FormHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path != "/":
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)

        def do_POST(self) -> None:
            if self.path != "/submit":
                self.send_error(404)
                return
            length = int(self.headers.get("Content-Length", "0"))
            fields = parse_qs(
                self.rfile.read(length).decode("utf-8"), keep_blank_values=True
            )
            received.append({key: values[-1] for key, values in fields.items()})
            body = b"<!doctype html><title>Submitted</title><h1>Request received</h1>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), FormHandler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with tempfile.TemporaryDirectory(prefix="browser-pilot-form-fill-", dir=PROJECT_ROOT) as temp_dir:
            output_dir = Path(temp_dir)
            record = json.loads(DATA_PATH.read_text(encoding="utf-8"))
            record.pop("Priority")
            data_path = output_dir / "sample.json"
            data_path.write_text(
                json.dumps(record, ensure_ascii=False), encoding="utf-8"
            )
            command = [
                "uv",
                "run",
                "browser-pilot",
                "form-fill",
                f"http://127.0.0.1:{server.server_port}/",
                "--data",
                str(data_path),
                "--out",
                str(output_dir),
                "--submit",
            ]
            environment = os.environ.copy()
            environment.setdefault(
                "UV_PROJECT_ENVIRONMENT",
                str(Path(os.environ.get("TMPDIR", "/tmp")) / "venv"),
            )
            result = subprocess.run(
                command,
                cwd=PROJECT_ROOT,
                check=False,
                capture_output=True,
                text=True,
                timeout=90,
                env=environment,
            )
            if result.returncode != 0:
                raise RuntimeError(
                    f"form-fill CLI failed with exit {result.returncode}:\n"
                    f"{result.stdout}{result.stderr}"
                )
            if not received or received[-1] != EXPECTED:
                raise RuntimeError(f"Form submission did not match the sample data: {received}")
            screenshots = list(output_dir.glob("*.png"))
            if len(screenshots) != 1 or not screenshots[0].is_file():
                raise RuntimeError(f"Expected one form-fill screenshot, found {screenshots}")
            if not screenshots[0].read_bytes().startswith(
                b"\x89PNG\r\n\x1a\n"
            ):
                raise RuntimeError(f"Form-fill screenshot is not a PNG: {screenshots[0]}")
            if "Taylor Example" not in result.stdout or "Screenshot" not in result.stdout:
                raise RuntimeError(
                    "form-fill output did not show matched fields and screenshot:\n"
                    f"{result.stdout}"
                )
            print("Form-fill smoke passed with the local sample form.")
            print(
                "Matched values reached the local form handler and screenshot was valid PNG."
            )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


if __name__ == "__main__":
    main()
