#!/usr/bin/env python3
"""Exercise page watches against a changing local website using real Chromium."""

from __future__ import annotations

import functools
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "page_watch" / "index.html"


class QuietNoCacheHandler(SimpleHTTPRequestHandler):
    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, _format: str, *args: object) -> None:
        pass


def cli_prefix() -> list[str]:
    cli = shutil.which("browser-pilot")
    if cli:
        return [cli]
    uv = shutil.which("uv")
    if not uv:
        raise RuntimeError("browser-pilot is not on PATH and uv is unavailable")
    return [uv, "run", "--project", str(ROOT), "browser-pilot"]


def run_cli(prefix: list[str], args: list[str], env: dict[str, str], expected: int = 0) -> str:
    result = subprocess.run(
        prefix + args,
        check=False,
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    output = result.stdout + result.stderr
    if result.returncode != expected:
        raise RuntimeError(
            f"browser-pilot {' '.join(args)} exited {result.returncode}, "
            f"expected {expected}:\n{output}"
        )
    print(output, end="")
    return output


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def main() -> int:
    tmpdir = Path(os.environ.get("TMPDIR", "/tmp"))
    os.environ.setdefault("UV_PROJECT_ENVIRONMENT", str(tmpdir / "venv"))
    prefix = cli_prefix()
    with tempfile.TemporaryDirectory(prefix=".page-watch-smoke-", dir=ROOT) as temporary:
        work = Path(temporary)
        site = work / "site"
        site.mkdir()
        served_page = site / "index.html"
        baseline_page = EXAMPLE.read_text(encoding="utf-8")
        changed_page = baseline_page.replace("$29.99", "$34.99")
        served_page.write_text(baseline_page, encoding="utf-8")

        handler = functools.partial(QuietNoCacheHandler, directory=str(site))
        server = ThreadingHTTPServer(("localhost", 0), handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://localhost:{server.server_port}/index.html"
            for _ in range(50):
                try:
                    with urlopen(url, timeout=1) as response:
                        if response.status == 200:
                            break
                except OSError:
                    time.sleep(0.1)
            else:
                raise RuntimeError("example web server did not become ready")

            env = os.environ.copy()
            env["BROWSER_PILOT_DATA_DIR"] = str(work / "data")
            env["BROWSER_PILOT_PROFILE"] = str(work / "profile")
            report = work / "changed.html"
            baseline_output = run_cli(
                prefix,
                ["watch", "add", "product-price", url, "--selector", "#price", "--screenshot"],
                env,
            )
            require("$29.99" in baseline_output, "add did not show the initial price preview")

            served_page.write_text(changed_page, encoding="utf-8")
            changed_output = run_cli(
                prefix,
                ["watch", "check", "product-price", "--screenshot", "--report", str(report)],
                env,
            )
            require("Status: changed" in changed_output, "changed price was not detected")
            require("$29.99" in changed_output and "$34.99" in changed_output,
                    "terminal report did not show before and after text")
            require(report.is_file(), "HTML change report was not written")
            report_html = report.read_text(encoding="utf-8")
            require("$29.99" in report_html and "$34.99" in report_html,
                    "HTML report did not contain before and after text")
            require("data:image/png;base64," in report_html,
                    "HTML report did not embed the requested screenshots")

            run_cli(prefix, ["watch", "accept", "product-price"], env)
            unchanged_output = run_cli(
                prefix,
                ["watch", "check", "product-price", "--report", str(work / "unchanged.html")],
                env,
            )
            require("Status: unchanged" in unchanged_output,
                    "accepted price was not used by the next check")

            served_page.write_text(
                changed_page.replace('<span id="price">$34.99</span>', "price unavailable"),
                encoding="utf-8",
            )
            missing_output = run_cli(
                prefix,
                ["watch", "check", "product-price", "--report", str(work / "missing.html")],
                env,
                expected=1,
            )
            require("Status: missing element" in missing_output,
                    "missing selector was not reported distinctly")

            served_page.write_text(changed_page, encoding="utf-8")
            recovered_output = run_cli(
                prefix,
                ["watch", "check", "product-price", "--report", str(work / "recovered.html")],
                env,
            )
            require("Status: unchanged" in recovered_output,
                    "missing element silently replaced the accepted baseline")

            server.shutdown()
            thread.join(timeout=5)
            server.server_close()
            failed_output = run_cli(
                prefix,
                ["watch", "check", "product-price", "--report", str(work / "failed.html")],
                env,
                expected=2,
            )
            require("Status: page-load failure" in failed_output,
                    "network failure was not reported distinctly")
            watches = json.loads((work / "data" / "page-watches.json").read_text(encoding="utf-8"))
            require(watches[0]["baseline_text"] == "$34.99",
                    "page-load failure silently replaced the accepted baseline")
            print("Page watch smoke completed: changed, accepted, unchanged, missing selector, and page-load failure.")
        finally:
            server.shutdown()
            thread.join(timeout=5)
            server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
