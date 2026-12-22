#!/usr/bin/env python3
"""Verify parameterized runs and scripts against a local form fixture."""

from __future__ import annotations

import html
import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SAMPLE_RECIPE = ROOT / "examples" / "recipe_recorder" / "form_submission.yaml"
RECIPE_NAME = "smoke-input-variables"
INPUTS_A = {
    "name": "Input Replay Applicant A",
    "email": "input-a@example.test",
    "category": "research",
    "details": "First parameterized submission.",
}
INPUTS_B = {
    "name": "Input Replay Applicant B",
    "email": "input-b@example.test",
    "category": "support",
    "details": "Second parameterized submission.",
}


class FixtureServer(ThreadingHTTPServer):
    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), FixtureHandler)
        self.submissions: list[dict[str, str]] = []
        self.page_results: list[dict[str, object]] = []


class FixtureHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path not in ("/", "/favicon.ico"):
            self.send_error(404)
            return
        body = FORM_PAGE if self.path == "/" else b""
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        if self.path != "/submit":
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", "0"))
        encoded = self.rfile.read(length).decode("utf-8")
        values = parse_qs(encoded, keep_blank_values=True)
        submission = {key: entries[-1] for key, entries in values.items()}
        server = self.server
        if not isinstance(server, FixtureServer):
            raise RuntimeError("unexpected fixture server type")
        server.submissions.append(submission)

        fields = {
            "name": html.escape(submission.get("name", "")),
            "email": html.escape(submission.get("email", "")),
            "category": html.escape(submission.get("category", "")),
            "details": html.escape(submission.get("details", "")),
        }
        category = html.escape(submission.get("category", ""))
        details = html.escape(submission.get("details", ""))
        result = "提交成功"
        body = (
            "<!doctype html><html lang='en'><meta charset='utf-8'>"
            "<title>Application received</title><main>"
            "<h1 id='confirmation'>申请已收到</h1>"
            f"<p id='submission-result'>{result}</p>"
            f"<dl><dt>Name</dt><dd id='submitted-name'>{fields['name']}</dd>"
            f"<dt>Email</dt><dd id='submitted-email'>{fields['email']}</dd>"
            f"<dt>Category</dt><dd id='submitted-category'>{fields['category']}</dd>"
            f"<dt>Details</dt><dd id='submitted-details'>{fields['details']}</dd></dl>"
            f"<p>Category: {category}</p><p>{details}</p>"
            "</main></html>"
        ).encode("utf-8")
        server.page_results.append(
            {
                "fields": submission,
                "confirmation": "申请已收到",
                "result": result,
            }
        )
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        del format, args


FORM_PAGE = b"""<!doctype html>
<html lang="en"><meta charset="utf-8"><title>Application form</title>
<main><h1>Application</h1>
<form action="/submit" method="post">
  <label>Name <input name="name" required></label>
  <label>Email <input name="email" type="email" required></label>
  <label>Category <select name="category" required>
    <option value="">Choose one</option>
    <option value="research">Research</option>
    <option value="support">Support</option>
  </select></label>
  <label>Details <textarea name="details" required></textarea></label>
  <button type="submit">Submit</button>
</form></main></html>
"""


def run_command(
    arguments: list[str],
    *,
    cwd: Path,
    environment: dict[str, str],
    operation: str,
    commands: list[dict[str, object]],
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        arguments,
        cwd=cwd,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=120,
    )
    commands.append(
        {
            "operation": operation,
            "command": shlex.join(arguments),
            "cwd": str(cwd),
            "exit_code": result.returncode,
            "stdout": result.stdout,
            "stderr": result.stderr,
        }
    )
    return result


def run_cli(
    *arguments: str,
    operation: str,
    commands: list[dict[str, object]],
) -> subprocess.CompletedProcess[str]:
    executable = shutil.which("browser-pilot")
    if executable is None:
        raise RuntimeError(
            "browser-pilot executable not found; install the project and run this "
            "smoke in its environment (for example, with `uv run`)."
        )
    environment = os.environ.copy()
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    return run_command(
        [executable, *arguments],
        cwd=ROOT,
        environment=environment,
        operation=operation,
        commands=commands,
    )


def require_success(
    result: subprocess.CompletedProcess[str], operation: str
) -> None:
    if result.returncode:
        raise RuntimeError(
            f"{operation} failed with exit code {result.returncode}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )


def run_recipe(
    profile: Path,
    output_dir: Path,
    inputs: dict[str, str],
    *,
    operation: str,
    commands: list[dict[str, object]],
) -> subprocess.CompletedProcess[str]:
    arguments = ["recipe", "run", RECIPE_NAME, "--profile", str(profile)]
    for name, value in inputs.items():
        arguments.extend(("--param", f"{name}={value}"))
    arguments.extend(("--out", str(output_dir)))
    return run_cli(*arguments, operation=operation, commands=commands)


def run_exported_script(
    script_path: Path,
    inputs: dict[str, str],
    *,
    operation: str,
    commands: list[dict[str, object]],
) -> subprocess.CompletedProcess[str]:
    arguments = [sys.executable, str(script_path)]
    for name, value in inputs.items():
        arguments.extend(("--param", f"{name}={value}"))
    environment = os.environ.copy()
    return run_command(
        arguments,
        cwd=script_path.parent,
        environment=environment,
        operation=operation,
        commands=commands,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--evidence",
        type=Path,
        help="write command transcript and submitted page values as JSON",
    )
    arguments = parser.parse_args()
    commands: list[dict[str, object]] = []
    server: FixtureServer | None = None
    recipe_snapshot: str | None = None
    script_snapshot: str | None = None
    status = "running"
    failure: str | None = None

    try:
        with tempfile.TemporaryDirectory(prefix="browser-pilot-input-variables-") as temporary:
            workspace = Path(temporary)
            profile = workspace / "profile"
            recipe_path = workspace / "form-submission.yaml"
            run_output_a = workspace / "run-a-results"
            run_output_b = workspace / "run-b-results"
            script_path = workspace / "form-submission.py"

            recipe = yaml.safe_load(SAMPLE_RECIPE.read_text(encoding="utf-8"))
            steps = recipe.get("steps") if isinstance(recipe, dict) else None
            if not isinstance(steps, list) or not steps or "navigate" not in steps[0]:
                raise RuntimeError(f"sample recipe has no first navigate step: {SAMPLE_RECIPE}")
            parameter_selectors = {
                'input[name="name"]': "name",
                'input[name="email"]': "email",
                'select[name="category"]': "category",
                'textarea[name="details"]': "details",
            }
            replaced_parameters: set[str] = set()
            for step in steps:
                for action in ("fill", "select"):
                    config = step.get(action) if isinstance(step, dict) else None
                    if not isinstance(config, dict):
                        continue
                    parameter = parameter_selectors.get(config.get("selector"))
                    if parameter is not None:
                        config["value"] = f"{{{{param:{parameter}}}}}"
                        replaced_parameters.add(parameter)

            expected_parameters = set(parameter_selectors.values())
            if replaced_parameters != expected_parameters:
                missing = sorted(expected_parameters - replaced_parameters)
                raise RuntimeError(
                    f"sample recipe did not expose expected parameter fields: {missing}"
                )

            for field, element_id in {
                "name": "submitted-name",
                "email": "submitted-email",
                "category": "submitted-category",
                "details": "submitted-details",
            }.items():
                steps.append(
                    {
                        "assert": {
                            "selector": f"#{element_id}",
                            "text": f"{{{{param:{field}}}}}",
                        }
                    }
                )
            steps.append(
                {"assert": {"selector": "#submission-result", "text": "提交成功"}}
            )

            server = FixtureServer()
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                steps[0]["navigate"]["url"] = f"http://127.0.0.1:{server.server_port}/"
                recipe_path.write_text(
                    yaml.safe_dump(recipe, allow_unicode=True, sort_keys=False),
                    encoding="utf-8",
                )
                recipe_snapshot = recipe_path.read_text(encoding="utf-8")

                created = run_cli(
                    "recipe",
                    "create",
                    RECIPE_NAME,
                    "--file",
                    str(recipe_path),
                    "--profile",
                    str(profile),
                    operation="create local parameterized recipe",
                    commands=commands,
                )
                require_success(created, "recipe create")

                run_a = run_recipe(
                    profile,
                    run_output_a,
                    INPUTS_A,
                    operation="named recipe run with input set A",
                    commands=commands,
                )
                require_success(run_a, "recipe run with input set A")
                if server.submissions != [INPUTS_A]:
                    raise RuntimeError(
                        f"recipe run submitted unexpected inputs: {server.submissions}"
                    )

                run_b = run_recipe(
                    profile,
                    run_output_b,
                    INPUTS_B,
                    operation="named recipe run with input set B",
                    commands=commands,
                )
                require_success(run_b, "recipe run with input set B")
                if server.submissions != [INPUTS_A, INPUTS_B]:
                    raise RuntimeError(
                        "named recipe runs submitted unexpected inputs: "
                        f"{server.submissions}"
                    )

                missing_inputs = dict(INPUTS_B)
                missing_inputs.pop("email")
                missing_run = run_recipe(
                    profile,
                    workspace / "run-missing-results",
                    missing_inputs,
                    operation="named recipe run without required email",
                    commands=commands,
                )
                if missing_run.returncode != 2:
                    raise RuntimeError(
                        "recipe run with a missing input should exit with code 2, got "
                        f"{missing_run.returncode}\nstdout:\n{missing_run.stdout}\n"
                        f"stderr:\n{missing_run.stderr}"
                    )
                if "email" not in missing_run.stderr or "--param" not in missing_run.stderr:
                    raise RuntimeError(
                        f"missing-parameter error was not actionable:\n{missing_run.stderr}"
                    )
                if server.submissions != [INPUTS_A, INPUTS_B]:
                    raise RuntimeError(
                        "recipe run with a missing input unexpectedly submitted the form: "
                        f"{server.submissions}"
                    )

                exported = run_cli(
                    "recipe",
                    "script",
                    RECIPE_NAME,
                    "--profile",
                    str(profile),
                    "--out",
                    str(script_path),
                    operation="export parameterized Playwright script",
                    commands=commands,
                )
                require_success(exported, "recipe history script")
                if not script_path.is_file():
                    raise RuntimeError(f"CLI did not write the exported script: {script_path}")
                script_snapshot = script_path.read_text(encoding="utf-8")

                generated_a = run_exported_script(
                    script_path,
                    INPUTS_A,
                    operation="exported script replay with input set A",
                    commands=commands,
                )
                require_success(generated_a, "exported Playwright script with input set A")
                if server.submissions != [INPUTS_A, INPUTS_B, INPUTS_A]:
                    raise RuntimeError(
                        "exported script with input set A submitted unexpected inputs: "
                        f"{server.submissions}"
                    )

                generated_b = run_exported_script(
                    script_path,
                    INPUTS_B,
                    operation="exported script replay with input set B",
                    commands=commands,
                )
                require_success(generated_b, "exported Playwright script with input set B")
                expected_submissions = [INPUTS_A, INPUTS_B, INPUTS_A, INPUTS_B]
                if server.submissions != expected_submissions:
                    raise RuntimeError(
                        "exported script with input set B submitted unexpected inputs: "
                        f"{server.submissions}"
                    )

                missing_inputs = dict(INPUTS_B)
                missing_inputs.pop("email")
                missing = run_exported_script(
                    script_path,
                    missing_inputs,
                    operation="exported script replay without required email",
                    commands=commands,
                )
                if missing.returncode != 2:
                    raise RuntimeError(
                        "exported script with a missing input should exit with code 2, got "
                        f"{missing.returncode}\nstdout:\n{missing.stdout}\nstderr:\n{missing.stderr}"
                    )
                if "email" not in missing.stderr:
                    raise RuntimeError(
                        f"missing-parameter error was not reported:\n{missing.stderr}"
                    )
                if server.submissions != expected_submissions:
                    raise RuntimeError(
                        "exported script with a missing input unexpectedly submitted the form: "
                        f"{server.submissions}"
                    )

                print("Real CLI recipe input-variable smoke test passed.")
                print("Verified named recipe and exported-script parameter sets A and B.")
                print("Verified each final page field and successful submission result.")
                print(
                    "Verified missing required input fails for the CLI and exported script "
                    "without another submission."
                )
                print(f"Verified submission order: {expected_submissions}")
                print(run_a.stdout.strip())
                print(run_b.stdout.strip())
                print(generated_b.stdout.strip())
            finally:
                server.shutdown()
                server.server_close()
                worker.join(timeout=2)
        status = "passed"
        return 0
    except Exception as error:
        status = "failed"
        failure = f"{type(error).__name__}: {error}"
        raise
    finally:
        if arguments.evidence is not None:
            page_operations = [
                "named recipe run with input set A",
                "named recipe run with input set B",
                "exported script replay with input set A",
                "exported script replay with input set B",
            ]
            report = {
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "status": status,
                "failure": failure,
                "input_sets": {"A": INPUTS_A, "B": INPUTS_B},
                "commands": commands,
                "parameterized_recipe_yaml": recipe_snapshot,
                "exported_script_source": script_snapshot,
                "page_results": [
                    {"operation": page_operations[index], **result}
                    for index, result in enumerate(
                        server.page_results if server is not None else []
                    )
                ],
            }
            arguments.evidence.parent.mkdir(parents=True, exist_ok=True)
            arguments.evidence.write_text(
                json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )


if __name__ == "__main__":
    raise SystemExit(main())
