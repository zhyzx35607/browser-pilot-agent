#!/usr/bin/env python3
"""Run a recipe through the CLI, export its run snapshot, and execute it."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from examples.recorder.server import make_handler

SAMPLE_RECIPE = ROOT / "examples" / "recipe_recorder" / "form_submission.yaml"
RECIPE_NAME = "smoke-script-export"
EXPECTED_DESCRIPTION = "Open the local form and submit the sample application."
EXPECTED_SUBMISSION = {
    "name": "林青",
    "email": "demo@example.test",
    "category": "research",
    "details": "通过 Browser Pilot 配方提交的示例申请。",
}


def run_cli(*arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    project_path = str(ROOT)
    existing_python_path = environment.get("PYTHONPATH")
    environment["PYTHONPATH"] = (
        project_path
        if not existing_python_path
        else os.pathsep.join((project_path, existing_python_path))
    )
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


def require_success(
    result: subprocess.CompletedProcess[str], operation: str
) -> None:
    if result.returncode:
        raise RuntimeError(
            f"{operation} failed with exit code {result.returncode}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )


def read_submission(receipt_path: Path, operation: str) -> dict[str, str]:
    if not receipt_path.is_file():
        raise RuntimeError(f"{operation} did not submit the local form")
    submission = json.loads(receipt_path.read_text(encoding="utf-8"))
    if submission != EXPECTED_SUBMISSION:
        raise RuntimeError(f"{operation} submitted unexpected fields: {submission}")
    return submission


def run_id_from_output(output: str) -> str:
    prefix = "运行记录 ID："
    run_ids = [
        line.removeprefix(prefix).strip()
        for line in output.splitlines()
        if line.startswith(prefix)
    ]
    if len(run_ids) != 1 or not run_ids[0]:
        raise RuntimeError(f"CLI did not report exactly one run ID:\n{output}")
    return run_ids[0]


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="browser-pilot-script-export-") as temporary:
        workspace = Path(temporary)
        profile = workspace / "profile"
        recipe_path = workspace / "form-submission.yaml"
        recipe_results = workspace / "recipe-results"
        script_path = workspace / "form-submission.py"
        receipt_path = workspace / "submission.json"

        recipe = yaml.safe_load(SAMPLE_RECIPE.read_text(encoding="utf-8"))
        steps = recipe.get("steps") if isinstance(recipe, dict) else None
        if not isinstance(steps, list) or not steps or "navigate" not in steps[0]:
            raise RuntimeError(f"sample recipe has no first navigate step: {SAMPLE_RECIPE}")

        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(receipt_path))
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            steps[0]["navigate"]["url"] = f"http://127.0.0.1:{server.server_port}/"
            steps[0]["navigate"]["description"] = EXPECTED_DESCRIPTION
            recipe_path.write_text(
                yaml.safe_dump(recipe, allow_unicode=True, sort_keys=False),
                encoding="utf-8",
            )

            created = run_cli(
                "recipe",
                "create",
                RECIPE_NAME,
                "--file",
                str(recipe_path),
                "--profile",
                str(profile),
            )
            require_success(created, "recipe create")

            run = run_cli(
                "recipe",
                "run",
                RECIPE_NAME,
                "--profile",
                str(profile),
                "--out",
                str(recipe_results),
            )
            require_success(run, "recipe run")
            if "任务配方已完成" not in run.stdout:
                raise RuntimeError(f"CLI did not report recipe completion:\n{run.stdout}")
            read_submission(receipt_path, "recipe run")
            run_id = run_id_from_output(run.stdout)

            exported = run_cli(
                "recipe",
                "history",
                "script",
                run_id,
                "--profile",
                str(profile),
                "--out",
                str(script_path),
            )
            require_success(exported, "recipe history script")
            if "已导出 Playwright 脚本" not in exported.stdout:
                raise RuntimeError(f"CLI did not confirm script export:\n{exported.stdout}")
            if not script_path.is_file():
                raise RuntimeError(f"CLI did not write the exported script: {script_path}")
            script_text = script_path.read_text(encoding="utf-8")
            for expected in ("sync_playwright", EXPECTED_DESCRIPTION, "form-submission.png"):
                if expected not in script_text:
                    raise RuntimeError(f"exported script is missing {expected!r}")

            receipt_path.unlink()
            environment = os.environ.copy()
            environment["PYTHONDONTWRITEBYTECODE"] = "1"
            generated = subprocess.run(
                [sys.executable, str(script_path)],
                cwd=workspace,
                env=environment,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
                timeout=120,
            )
            require_success(generated, "exported Playwright script")
            read_submission(receipt_path, "exported Playwright script")

            completed_steps = re.findall(r"^步骤 \d+ 完成：", generated.stdout, re.MULTILINE)
            if len(completed_steps) != len(steps):
                raise RuntimeError(
                    "generated script did not report every recipe step:\n"
                    f"{generated.stdout}"
                )

            screenshot = workspace / "results" / "form-submission.png"
            if not screenshot.is_file() or not screenshot.read_bytes().startswith(
                b"\x89PNG\r\n\x1a\n"
            ):
                raise RuntimeError(
                    f"generated script did not create a PNG screenshot: {screenshot}"
                )

            print("Real Browser Pilot run-script-export smoke test passed.")
            print(f"Verified run {run_id}, submitted fields, step output, and screenshot.")
            print(generated.stdout.strip())
        finally:
            server.shutdown()
            server.server_close()
            worker.join(timeout=2)
    return 0
if __name__ == "__main__":
    raise SystemExit(main())
