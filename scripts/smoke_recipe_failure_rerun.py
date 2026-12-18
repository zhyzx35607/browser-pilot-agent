#!/usr/bin/env python3
"""Verify a failed recipe's suggested rerun command against a changing page."""

from __future__ import annotations

import csv
import os
import shlex
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
RERUN_MARKER = "可手动执行以下脱敏命令重试（不会自动执行）："
EXPECTED_ROWS = [
    {"name": "Blue mug", "status": "Ready"},
    {"name": "Green bowl", "status": "Packed"},
]


class FixtureServer(ThreadingHTTPServer):
    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), FixtureHandler)
        self.page_lock = threading.Lock()
        self.page_html = """<!doctype html><html><meta charset="utf-8">
<title>Recipe rerun fixture</title><main><h1>Inventory is loading</h1></main></html>"""

    def update_page(self, page_html: str) -> None:
        with self.page_lock:
            self.page_html = page_html


class FixtureHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if urlsplit(self.path).path != "/":
            self.send_error(404)
            return
        server = self.server
        if not isinstance(server, FixtureServer):
            self.send_error(500)
            return
        with server.page_lock:
            body = server.page_html.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        del format, args


def require(
    condition: bool,
    message: str,
    result: subprocess.CompletedProcess[str] | None = None,
) -> None:
    if condition:
        return
    if result is not None:
        message += f"\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    raise RuntimeError(message)


def prepare_environment(launcher_dir: Path) -> dict[str, str]:
    launcher_dir.mkdir()
    launcher = launcher_dir / "browser-pilot"
    launcher.write_text(
        "#!/bin/sh\n"
        f"exec {shlex.quote(sys.executable)} -m browser_pilot.cli \"$@\"\n",
        encoding="utf-8",
    )
    launcher.chmod(0o755)

    environment = os.environ.copy()
    python_paths = [str(ROOT)]
    if environment.get("PYTHONPATH"):
        python_paths.append(environment["PYTHONPATH"])
    environment["PYTHONPATH"] = os.pathsep.join(python_paths)
    environment["PATH"] = os.pathsep.join(
        (str(launcher_dir), environment.get("PATH", ""))
    )
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    return environment


def run_cli(
    arguments: list[str], environment: dict[str, str]
) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-m", "browser_pilot.cli", *arguments]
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
    print(f"Command: {shlex.join(command)}")
    print(f"Exit code: {result.returncode}")
    return result


def parse_rerun_command(stderr: str) -> tuple[str, list[str]]:
    lines = stderr.splitlines()
    marker_indexes = [index for index, line in enumerate(lines) if line == RERUN_MARKER]
    if len(marker_indexes) != 1:
        raise RuntimeError(
            f"expected exactly one suggested rerun command marker, found {len(marker_indexes)}\n"
            f"stderr:\n{stderr}"
        )
    command_index = marker_indexes[0] + 1
    if command_index >= len(lines) or not lines[command_index].strip():
        raise RuntimeError(f"rerun command is missing after marker:\n{stderr}")
    command_text = lines[command_index].strip()
    try:
        arguments = shlex.split(command_text)
    except ValueError as exc:
        raise RuntimeError(f"could not parse suggested rerun command: {exc}") from exc
    return command_text, arguments


def wait_for_server(page_url: str, thread: threading.Thread) -> None:
    for _ in range(50):
        if not thread.is_alive():
            raise RuntimeError("local HTTP fixture server exited before becoming ready")
        try:
            with urlopen(page_url, timeout=1) as response:
                if response.status == 200:
                    return
        except (OSError, URLError):
            time.sleep(0.1)
    raise RuntimeError("local HTTP fixture server did not become ready")


def write_recipe(recipe_path: Path) -> None:
    recipe_path.write_text(
        "name: smoke-failure-rerun\n"
        "steps:\n"
        "  - navigate:\n"
        '      url: "{{url}}"\n'
        "  - wait-for:\n"
        '      selector: "#items"\n'
        "      state: visible\n"
        "      timeout: 1000\n"
        "  - extract-table:\n"
        "      name: items\n"
        '      selector: "#items"\n'
        "      columns:\n"
        '        name: "td:nth-child(1)"\n'
        '        status: "td:nth-child(2)"\n'
        "      format: csv\n",
        encoding="utf-8",
    )


def main() -> int:
    temp_root = Path(os.environ.get("TMPDIR", tempfile.gettempdir())).expanduser()
    if not temp_root.is_dir():
        raise RuntimeError(f"temporary directory does not exist: {temp_root}")

    with tempfile.TemporaryDirectory(
        prefix="browser pilot recipe rerun ", dir=temp_root
    ) as temporary:
        workspace = Path(temporary).resolve()
        recipe_path = workspace / "recipe's $draft with spaces.yaml"
        output_dir = workspace / "failed run output"
        write_recipe(recipe_path)
        environment = prepare_environment(workspace / "bin")

        server = FixtureServer()
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        page_url = f"http://127.0.0.1:{server.server_port}/"
        try:
            wait_for_server(page_url, server_thread)
            failed = run_cli(
                [
                    "recipe",
                    "replay",
                    str(recipe_path),
                    "--url",
                    page_url,
                    "--out",
                    str(output_dir),
                ],
                environment,
            )
            require(failed.returncode == 2, "recipe did not fail with exit code 2", failed)
            require("#items" in failed.stderr, "failure did not identify the missing #items element", failed)
            require(
                "不是断点续跑" in failed.stderr
                and "可能重复提交、下载等操作" in failed.stderr
                and "程序不会自动重跑" in failed.stderr,
                "failure output did not explain full-recipe rerun behavior",
                failed,
            )

            failure_report_path = output_dir / "failure.report.md"
            require(failure_report_path.is_file(), "CLI did not write failure.report.md", failed)
            failure_report = failure_report_path.read_text(encoding="utf-8")
            require("- 失败步骤：第 2 步（等待）" in failure_report, "failure report did not identify the wait-for step", failed)
            require("- 失败目标：#items" in failure_report, "failure report did not identify #items", failed)

            command_text, command_arguments = parse_rerun_command(failed.stderr)
            expected_arguments = [
                "browser-pilot",
                "recipe",
                "replay",
                str(recipe_path),
                "--url",
                page_url,
                "--out",
                str(output_dir),
            ]
            require(
                command_arguments == expected_arguments,
                "suggested rerun command has unexpected arguments:\n"
                f"{command_arguments!r}\nexpected:\n{expected_arguments!r}",
                failed,
            )
            report_command = failure_report.split("```sh\n", 1)[1].split("\n```", 1)[0]
            require(
                report_command == command_text,
                "stderr rerun command differs from failure report command",
                failed,
            )

            server.update_page(
                """<!doctype html><html><meta charset="utf-8">
<title>Recipe rerun fixture</title><main><table id="items"><tbody>
<tr><td>Blue mug</td><td>Ready</td></tr>
<tr><td>Green bowl</td><td>Packed</td></tr>
</tbody></table></main></html>"""
            )
            rerun = subprocess.run(
                ["sh", "-c", command_text],
                cwd=ROOT,
                env=environment,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
                timeout=120,
            )
            print(f"Command: {command_text}")
            print(f"Exit code: {rerun.returncode}")
            require(rerun.returncode == 0, "suggested rerun command did not succeed", rerun)
            require("任务配方已完成" in rerun.stdout, "rerun did not report recipe completion", rerun)

            extracted_path = output_dir / "items.csv"
            require(extracted_path.is_file(), "rerun did not write items.csv", rerun)
            with extracted_path.open(encoding="utf-8", newline="") as file:
                extracted_rows = list(csv.DictReader(file))
            require(
                extracted_rows == EXPECTED_ROWS,
                f"rerun extracted unexpected rows: {extracted_rows!r}",
                rerun,
            )
            require((output_dir / "report.md").is_file(), "rerun did not write report.md", rerun)
            print("Failure rerun smoke test passed; extracted rows match the updated page.")
        finally:
            server.shutdown()
            server.server_close()
            server_thread.join(timeout=5)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
