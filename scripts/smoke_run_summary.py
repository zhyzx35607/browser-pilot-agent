#!/usr/bin/env python3
"""Exercise successful and failed recipe run summaries with real Chromium."""

from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
import tempfile
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
SUCCESS_RECIPE = "smoke-run-summary-success"
FAILURE_RECIPE = "smoke-run-summary-failure"


class QuietFixtureHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args: object, directory: str, **kwargs: object) -> None:
        super().__init__(*args, directory=directory, **kwargs)

    def log_message(self, format: str, *args: object) -> None:
        del format, args


class FixtureServer(ThreadingHTTPServer):
    """Serve the local HTML page replayed by Chromium."""


def run_cli(*arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    project_paths = [str(ROOT)]
    existing_python_path = environment.get("PYTHONPATH")
    if existing_python_path:
        project_paths.append(existing_python_path)
    environment["PYTHONPATH"] = os.pathsep.join(project_paths)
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


def require(condition: bool, message: str, result: subprocess.CompletedProcess[str] | None = None) -> None:
    if condition:
        return
    if result is not None:
        message += f"\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    raise RuntimeError(message)


def create_fixtures(workspace: Path) -> tuple[Path, Path, Path]:
    fixture_dir = workspace / "fixture"
    fixture_dir.mkdir()
    (fixture_dir / "index.html").write_text(
        "<!doctype html><html lang='en'><meta charset='utf-8'>"
        "<title>Run summary fixture</title>"
        "<main><h1 id='ready'>Run summary fixture</h1>"
        "<ul><li class='item' data-id='A-1'>Green tea</li>"
        "<li class='item' data-id='A-2'>Oolong tea</li></ul></main></html>",
        encoding="utf-8",
    )

    success_recipe = workspace / "success.yaml"
    success_recipe.write_text(
        f"name: {SUCCESS_RECIPE}\n"
        "format: both\n"
        "steps:\n"
        "  - navigate:\n"
        "      url: '{{url}}'\n"
        "  - wait-for:\n"
        "      selector: '#ready'\n"
        "      state: visible\n"
        "  - assert:\n"
        "      selector: '#ready'\n"
        "      text: Run summary fixture\n"
        "  - extract:\n"
        "      name: items\n"
        "      selector: '.item'\n"
        "      format: both\n"
        "      fields:\n"
        "        id:\n"
        "          attribute: data-id\n"
        "        label: text\n"
        "  - screenshot:\n"
        "      name: success-capture\n"
        "      full_page: true\n",
        encoding="utf-8",
    )

    failure_recipe = workspace / "failure.yaml"
    failure_recipe.write_text(
        f"name: {FAILURE_RECIPE}\n"
        "steps:\n"
        "  - navigate:\n"
        "      url: '{{url}}'\n"
        "  - assert:\n"
        "      selector: '#ready'\n"
        "      text: Expected missing text\n"
        "  - wait-for:\n"
        "      selector: '#never-reached'\n"
        "      state: visible\n"
        "  - screenshot:\n"
        "      name: never-reached\n"
        "      full_page: true\n",
        encoding="utf-8",
    )
    return fixture_dir, success_recipe, failure_recipe


def read_run_record(output_dir: Path) -> tuple[str, dict[str, object]]:
    record_paths = list((output_dir / "runs").glob("*/run.json"))
    require(len(record_paths) == 1, f"expected one run record, found {record_paths}")
    record_path = record_paths[0]
    record = json.loads(record_path.read_text(encoding="utf-8"))
    require(isinstance(record, dict), f"run record is not a JSON object: {record_path}")
    run_id = str(record.get("run_id", ""))
    require(bool(run_id) and record_path.parent.name == run_id, f"invalid run ID in {record_path}")
    return run_id, record


def verify_archives(
    output_dir: Path,
    profile: Path,
    run_id: str,
    expected_record: dict[str, object],
) -> None:
    archive_dirs = (
        output_dir / "runs" / run_id,
        profile / "run_history" / run_id,
    )
    for archive_dir in archive_dirs:
        record_path = archive_dir / "run.json"
        require(record_path.is_file(), f"archived run record is missing: {record_path}")
        archived_record = json.loads(record_path.read_text(encoding="utf-8"))
        require(archived_record == expected_record, f"archived record differs: {record_path}")
        artifacts = expected_record.get("artifacts")
        require(isinstance(artifacts, list), f"run record has no artifact list: {record_path}")
        for artifact in artifacts:
            artifact_path = archive_dir / str(artifact)
            require(artifact_path.is_file(), f"archived artifact is missing: {artifact_path}")


def verify_success(
    result: subprocess.CompletedProcess[str], output_dir: Path, profile: Path
) -> str:
    require(result.returncode == 0, f"successful replay returned {result.returncode}", result)
    expected_summary = (
        "运行摘要：",
        "状态：成功",
        f"任务配方：{SUCCESS_RECIPE}",
        "步骤：5/5",
        "提取数量：2 行",
        "- items：2 行",
        f"执行报告：{output_dir / 'report.md'}",
    )
    for expected in expected_summary:
        require(expected in result.stdout, f"success output is missing {expected!r}", result)

    run_id, record = read_run_record(output_dir)
    require(record.get("recipe") == SUCCESS_RECIPE, f"unexpected recipe record: {record}")
    require(record.get("status") == "success", f"success record has wrong status: {record}")
    steps = record.get("steps")
    require(isinstance(steps, list), f"success record has no steps: {record}")
    require(
        [step.get("action") for step in steps if isinstance(step, dict)]
        == ["navigate", "wait-for", "assert", "extract", "screenshot"],
        f"success record has unexpected steps: {steps}",
    )
    require(
        all(isinstance(step, dict) and step.get("status") == "success" for step in steps),
        f"not all successful run steps succeeded: {steps}",
    )

    json_path = output_dir / "items.json"
    csv_path = output_dir / "items.csv"
    rows = json.loads(json_path.read_text(encoding="utf-8"))
    require(
        rows == [{"id": "A-1", "label": "Green tea"}, {"id": "A-2", "label": "Oolong tea"}],
        f"unexpected JSON extraction data: {rows}",
    )
    with csv_path.open(newline="", encoding="utf-8") as file:
        csv_rows = list(csv.DictReader(file))
    require(csv_rows == rows, f"CSV extraction does not match JSON: {csv_rows}")

    screenshot_path = output_dir / "success-capture.png"
    require(
        screenshot_path.is_file()
        and screenshot_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"),
        f"success screenshot is missing or not a PNG: {screenshot_path}",
    )
    report_path = output_dir / "report.md"
    require(report_path.is_file(), f"success report is missing: {report_path}")
    report = report_path.read_text(encoding="utf-8")
    for expected in (f"# Browser Pilot run: {SUCCESS_RECIPE}", "4. Extracted 2 rows as json, csv"):
        require(expected in report, f"success report is missing {expected!r}")

    require(f"运行记录 ID：{run_id}" in result.stdout, "success output omits run ID", result)
    require(
        f"运行记录：{output_dir / 'runs' / run_id / 'run.json'}" in result.stdout,
        "success output omits run record path",
        result,
    )
    verify_archives(output_dir, profile, run_id, record)
    return run_id


def verify_failure(
    result: subprocess.CompletedProcess[str], output_dir: Path, profile: Path
) -> str:
    require(result.returncode == 2, f"failed replay returned {result.returncode}, expected 2", result)
    run_id, record = read_run_record(output_dir)
    expected_errors = (
        f"配方执行失败：{FAILURE_RECIPE}",
        "失败步骤：第 2 步（断言）",
        "失败目标：#ready",
        "原始错误：第 2 步断言失败：'#ready' 的文本应等于 'Expected missing text'，实际为 'Run summary fixture'",
        f"失败现场报告：{output_dir / 'failure.report.md'}",
        f"失败现场截图：{output_dir / 'failure.png'}",
        f"运行记录 ID：{run_id}",
        f"运行记录：{output_dir / 'runs' / run_id / 'run.json'}",
    )
    for expected in expected_errors:
        require(expected in result.stderr, f"failure output is missing {expected!r}", result)

    require(record.get("recipe") == FAILURE_RECIPE, f"unexpected failure record: {record}")
    require(record.get("status") == "failed", f"failed record has wrong status: {record}")
    require(record.get("failure_step") == 2, f"wrong failure step in record: {record}")
    require(record.get("failure_action") == "assert", f"wrong failure action in record: {record}")
    require(record.get("failure_target") == "#ready", f"wrong failure target in record: {record}")
    steps = record.get("steps")
    require(isinstance(steps, list), f"failure record has no steps: {record}")
    require(
        [step.get("status") for step in steps if isinstance(step, dict)]
        == ["success", "failed", "pending", "pending"],
        f"failure record has unexpected step statuses: {steps}",
    )
    require(
        [step.get("action") for step in steps if isinstance(step, dict)]
        == ["navigate", "assert", "wait-for", "screenshot"],
        f"failure record has unexpected steps: {steps}",
    )

    report_path = output_dir / "failure.report.md"
    screenshot_path = output_dir / "failure.png"
    require(report_path.is_file(), f"failure report is missing: {report_path}")
    require(
        screenshot_path.is_file()
        and screenshot_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"),
        f"failure screenshot is missing or not a PNG: {screenshot_path}",
    )
    failure_report = report_path.read_text(encoding="utf-8")
    for expected in (
        f"# 配方执行失败：{FAILURE_RECIPE}",
        "- 失败步骤：第 2 步（断言）",
        "- 失败目标：#ready",
        "- 原始错误：第 2 步断言失败：'#ready' 的文本应等于 'Expected missing text'，实际为 'Run summary fixture'",
        "![失败现场截图](failure.png)",
    ):
        require(expected in failure_report, f"failure report is missing {expected!r}")
    verify_archives(output_dir, profile, run_id, record)
    return run_id


def main() -> int:
    temporary_root = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).expanduser()
    if not temporary_root.is_dir() or not os.access(temporary_root, os.W_OK):
        raise RuntimeError(f"TMPDIR must be an existing writable directory: {temporary_root}")

    with tempfile.TemporaryDirectory(
        prefix="browser-pilot-run-summary-", dir=temporary_root
    ) as temporary:
        workspace = Path(temporary)
        fixture_dir, success_recipe, failure_recipe = create_fixtures(workspace)
        success_output = workspace / "success-output"
        failure_output = workspace / "failure-output"
        profile = workspace / "profile"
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
            with urlopen(page_url, timeout=5) as response:
                require(response.status == 200, f"fixture server returned {response.status}")

            success = run_cli(
                "recipe", "replay", str(success_recipe),
                "--url", page_url,
                "--out", str(success_output),
                "--profile", str(profile),
            )
            success_run_id = verify_success(success, success_output, profile)

            failure = run_cli(
                "recipe", "replay", str(failure_recipe),
                "--url", page_url,
                "--out", str(failure_output),
                "--profile", str(profile),
            )
            failure_run_id = verify_failure(failure, failure_output, profile)

            print("Run-summary smoke test passed with real Chromium.")
            print(f"Verified successful run {success_run_id} and failed run {failure_run_id}.")
            print("Verified CLI summaries, extraction files, reports, screenshots, and both archives.")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
