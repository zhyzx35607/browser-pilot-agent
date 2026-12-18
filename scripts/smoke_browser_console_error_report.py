#!/usr/bin/env python3
"""Exercise the real console-errors CLI against a local Chromium fixture."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CONSOLE_ERROR = "SMOKE_CONSOLE_ERROR_MARKER"
PAGE_ERROR = "SMOKE_UNCAUGHT_PAGE_ERROR_MARKER"
QUERY_SECRET = "query-secret-smoke"
AUTHORIZATION_SECRET = "authorization-secret-smoke"
COOKIE_SECRET = "cookie-secret-smoke"
API_KEY_SECRET = "api-key-secret-smoke"


class FixtureHandler(BaseHTTPRequestHandler):
    observed_failure_headers: dict[str, str] = {}

    def do_GET(self) -> None:
        path = self.path.partition("?")[0]
        if path == "/":
            page = f"""<!doctype html>
<html><head><meta charset="utf-8"><title>Console error smoke</title></head>
<body><script type="module">
console.error({CONSOLE_ERROR!r});
await fetch("/private-failure", {{headers: {{
  "Authorization": {f"Bearer {AUTHORIZATION_SECRET}"!r},
  "X-Api-Key": {API_KEY_SECRET!r}
}}}});
setTimeout(() => {{ throw new Error({PAGE_ERROR!r}); }}, 0);
await new Promise(resolve => setTimeout(resolve, 50));
</script></body></html>""".encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header(
                "Set-Cookie", f"smoke_session={COOKIE_SECRET}; Path=/; SameSite=Lax"
            )
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)
            return

        if path == "/private-failure":
            type(self).observed_failure_headers = {
                key.lower(): self.headers.get(key, "")
                for key in ("Authorization", "Cookie", "X-Api-Key")
            }
            body = b"intentional smoke-test HTTP failure"
            self.send_response(503)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if path == "/favicon.ico":
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        self.send_error(404)

    def log_message(self, _format: str, *args: object) -> None:
        del args


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def main() -> int:
    with tempfile.TemporaryDirectory(
        prefix="browser-pilot-console-errors-"
    ) as temporary:
        workspace = Path(temporary)
        report_path = workspace / "console-errors.md"
        profile_path = workspace / "browser-profile"
        server = ThreadingHTTPServer(("127.0.0.1", 0), FixtureHandler)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            page_url = (
                f"http://127.0.0.1:{server.server_port}/?token={QUERY_SECRET}"
            )
            command = [
                sys.executable,
                "-m",
                "browser_pilot.cli",
                "console-errors",
                page_url,
                "--out",
                str(report_path),
                "--timeout",
                "5000",
                "--profile",
                str(profile_path),
            ]
            environment = os.environ.copy()
            environment["PYTHONDONTWRITEBYTECODE"] = "1"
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

            all_secrets = (
                QUERY_SECRET,
                AUTHORIZATION_SECRET,
                COOKIE_SECRET,
                API_KEY_SECRET,
            )
            process_output = "\n".join(
                part.strip() for part in (result.stdout, result.stderr) if part.strip()
            )
            for secret in all_secrets:
                process_output = process_output.replace(secret, "[已脱敏]")
            require(
                result.returncode == 0,
                f"console-errors CLI exited with status {result.returncode}: "
                f"{process_output[-4000:] or '(no output)' }",
            )
            require(
                report_path.is_file() and report_path.stat().st_size > 0,
                "console-errors CLI did not create a non-empty Markdown report",
            )
            report = report_path.read_text(encoding="utf-8")
            report_lower = report.lower()
            for expected in (CONSOLE_ERROR, PAGE_ERROR, "/private-failure", "503"):
                require(
                    expected.lower() in report_lower,
                    f"Markdown report is missing expected error evidence: {expected}",
                )
            require(
                "token" in report_lower,
                "Markdown report is missing the query parameter name",
            )
            for header_name in ("authorization", "cookie", "x-api-key"):
                require(
                    header_name in report_lower,
                    f"Markdown report is missing sensitive header key {header_name}",
                )

            combined_output = report + result.stdout + result.stderr
            for secret in all_secrets:
                require(
                    secret not in combined_output,
                    "CLI output or Markdown report contains a sensitive value",
                )

            observed_headers = FixtureHandler.observed_failure_headers
            require(
                observed_headers.get("authorization")
                == f"Bearer {AUTHORIZATION_SECRET}",
                "fixture failure request did not carry its Authorization header",
            )
            require(
                f"smoke_session={COOKIE_SECRET}"
                in observed_headers.get("cookie", ""),
                "fixture failure request did not carry its Cookie header",
            )
            require(
                observed_headers.get("x-api-key") == API_KEY_SECRET,
                "fixture failure request did not carry its X-Api-Key header",
            )

            print("通过：真实 Chromium CLI 报告错误、失败状态和脱敏字段。")
            print(f"报告：{report_path}")
            return 0
        finally:
            server.shutdown()
            server.server_close()
            worker.join(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
