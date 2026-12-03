#!/usr/bin/env python3
"""Serve the local comparison pages and exercise the installed CLI."""

from __future__ import annotations

import argparse
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples" / "page_compare"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("results/page-compare"))
    parser.add_argument("--launch", action="store_true", help="open the report after capture")
    args = parser.parse_args()
    cli = shutil.which("browser-pilot")
    if cli:
        cli_prefix = [cli]
    else:
        uv = shutil.which("uv")
        if not uv:
            parser.error("browser-pilot is not on PATH and uv is unavailable")
        cli_prefix = [uv, "run", "--project", str(ROOT), "browser-pilot"]
    output = args.out.expanduser()
    if not output.is_absolute():
        output = ROOT / output
    output = output.resolve()

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = subprocess.Popen(
        [sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1", "--directory", str(EXAMPLES)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        base_url = f"http://127.0.0.1:{port}"
        for _ in range(50):
            if server.poll() is not None:
                raise RuntimeError("example web server exited before becoming ready")
            try:
                with urlopen(f"{base_url}/before.html", timeout=1) as response:
                    if response.status == 200:
                        break
            except OSError:
                time.sleep(0.1)
        else:
            raise RuntimeError("example web server did not become ready")

        command = cli_prefix + [
            "compare-pages", f"{base_url}/before.html",
            "--compare-url", f"{base_url}/after.html", "--out", str(output),
        ]
        if args.launch:
            command.append("--launch")
        result = subprocess.run(command, cwd=ROOT, check=True, capture_output=True, text=True)
        print(result.stdout, end="")
        report = output / "report.html"
        if not report.is_file():
            raise RuntimeError(f"comparison report was not created: {report}")
        report_html = report.read_text(encoding="utf-8")
        for viewport in ("desktop", "mobile"):
            if f"<h2>{viewport} " not in report_html:
                raise RuntimeError(f"report is missing the {viewport} comparison")
            if not (output / viewport / "diff.png").is_file():
                raise RuntimeError(f"report is missing the {viewport} difference image")
            match = re.search(rf"^{viewport}: ([\d,]+) changed pixels", result.stdout, re.MULTILINE)
            if not match or int(match.group(1).replace(",", "")) == 0:
                raise RuntimeError(f"the {viewport} fixture comparison did not find changed pixels")
        print(f"Page comparison smoke completed: {report}")
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
