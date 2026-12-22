#!/usr/bin/env python3
"""Exercise runtime task inputs and exported scripts with real Chromium."""

from __future__ import annotations

import csv
import html
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from copy import deepcopy
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qs

import yaml


ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_DIR = ROOT / "examples" / "task_variables"
RECIPE_PATH = EXAMPLE_DIR / "search.yaml"
RECIPE_NAME = "smoke-task-variables"
RESULT_TITLES = (
    "北区城市图书馆夜读空间",
    "南区社区图书馆亲子活动",
    "北区创意市集志愿者招募",
)
LEGACY_VALUE = "保留固定中文输入的旧任务"
LEGACY_PAGE = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<title>旧任务提交测试</title><form action="/submit" method="post">
<input id="legacy-text" name="text"><button id="submit-button">提交</button>
</form></html>"""


class FixtureServer(ThreadingHTTPServer):
    def __init__(self, directory: Path, receipt_path: Path) -> None:
        super().__init__(
            ("127.0.0.1", 0), partial(FixtureHandler, directory=str(directory))
        )
        self.receipt_path = receipt_path
        self.requests: list[str] = []
        self.submissions: list[dict[str, str]] = []
        self.reset()

    def reset(self) -> None:
        self.requests.clear()
        self.submissions.clear()
        self.receipt_path.write_text("[]\n", encoding="utf-8")


class FixtureHandler(SimpleHTTPRequestHandler):
    def do_GET(self) -> None:
        server = self.server
        if not isinstance(server, FixtureServer):
            raise RuntimeError("unexpected fixture server type")
        server.requests.append(self.path)
        super().do_GET()

    def do_POST(self) -> None:
        if self.path != "/submit":
            self.send_error(404)
            return
        server = self.server
        if not isinstance(server, FixtureServer):
            raise RuntimeError("unexpected fixture server type")
        length = int(self.headers.get("Content-Length", "0"))
        values = parse_qs(self.rfile.read(length).decode("utf-8"), keep_blank_values=True)
        submission = {name: entries[-1] for name, entries in values.items()}
        server.submissions.append(submission)
        server.receipt_path.write_text(
            json.dumps(server.submissions, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        value = html.escape(submission.get("text", ""))
        body = (
            '<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
            f'<main id="confirmation">已提交：{value}</main>'
            '<input id="late-input"></html>'
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        del format, args


def run_command(
    command: list[str], environment: dict[str, str], *, cwd: Path = ROOT
) -> subprocess.CompletedProcess[str]:
    print(f"$ {shlex.join(command)}", flush=True)
    result = subprocess.run(
        command,
        cwd=cwd,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=120,
    )
    print(f"Exit code: {result.returncode}", flush=True)
    if result.stdout.strip():
        print(result.stdout.rstrip(), flush=True)
    if result.stderr.strip():
        print(result.stderr.rstrip(), flush=True)
    return result


def run_cli(
    environment: dict[str, str], *arguments: str
) -> subprocess.CompletedProcess[str]:
    return run_command(
        [sys.executable, "-m", "browser_pilot.cli", *arguments], environment
    )


def require_exit(result: subprocess.CompletedProcess[str], expected: int = 0) -> None:
    if result.returncode != expected:
        raise RuntimeError(f"expected exit code {expected}, got {result.returncode}")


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


def verify_search(output_dir: Path, title: str, area: str, operation: str) -> None:
    rows = json.loads((output_dir / "search-results.json").read_text(encoding="utf-8"))
    if not isinstance(rows, list) or len(rows) != 1 or set(rows[0]) != {"content"}:
        raise RuntimeError(f"{operation} extracted unexpected rows: {rows!r}")
    content = rows[0]["content"]
    if (
        "找到 1 条模拟结果" not in content
        or f"区域：{area}" not in content
        or [candidate for candidate in RESULT_TITLES if candidate in content] != [title]
    ):
        raise RuntimeError(f"{operation} displayed unexpected results: {content!r}")
    with (output_dir / "search-results.csv").open(encoding="utf-8", newline="") as file:
        if list(csv.DictReader(file)) != rows:
            raise RuntimeError(f"{operation} JSON and CSV page results differ")
    print(f"页面结果（{operation}）：\n{content}", flush=True)


def verify_no_submission(server: FixtureServer, operation: str) -> None:
    receipt = json.loads(server.receipt_path.read_text(encoding="utf-8"))
    if server.submissions or receipt or server.requests:
        raise RuntimeError(
            f"{operation} reached the page before rejecting missing variables: "
            f"requests={server.requests!r}, submissions={server.submissions!r}"
        )
    print(f"{operation}: server requests=0, submissions=0", flush=True)


def main() -> int:
    temporary_root = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).expanduser()
    with tempfile.TemporaryDirectory(
        prefix="browser-pilot-task-variables-", dir=temporary_root
    ) as temporary:
        workspace = Path(temporary).resolve()
        fixture_dir = workspace / "fixture"
        fixture_dir.mkdir()
        shutil.copyfile(EXAMPLE_DIR / "index.html", fixture_dir / "index.html")
        (fixture_dir / "legacy.html").write_text(LEGACY_PAGE, encoding="utf-8")
        profile = workspace / "profile"
        script_path = workspace / "search.py"
        script_workspace = workspace / "exported-script"
        script_workspace.mkdir()
        environment = os.environ.copy()
        environment["TMPDIR"] = str(workspace)
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        environment["PYTHONPATH"] = os.pathsep.join(
            filter(None, (str(ROOT), environment.get("PYTHONPATH")))
        )
        server = FixtureServer(fixture_dir, workspace / "submissions.json")
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            base_url = f"http://127.0.0.1:{server.server_port}"
            created = run_cli(
                environment, "recipe", "create", RECIPE_NAME,
                "--file", str(RECIPE_PATH), "--profile", str(profile),
            )
            require_exit(created)
            template_path = profile / "recipes" / f"{RECIPE_NAME}.yaml"
            original_template = template_path.read_bytes()
            first_run_id = ""
            for index, (query, area, title) in enumerate(
                (
                    ("图书馆", "南区", RESULT_TITLES[1]),
                    ("志愿者", "北区", RESULT_TITLES[2]),
                ),
                start=1,
            ):
                output_dir = workspace / f"search-{index}"
                completed = run_cli(
                    environment, "recipe", "run" if index == 1 else "replay", RECIPE_NAME,
                    "--profile", str(profile), "--url", f"{base_url}/index.html",
                    "--var", f"query={query}", "--var", f"area={area}",
                    "--out", str(output_dir),
                )
                require_exit(completed)
                verify_search(output_dir, title, area, f"{query} / {area}")
                if index == 1:
                    first_run_id = run_id_from_output(completed.stdout)
            if template_path.read_bytes() != original_template:
                raise RuntimeError("runtime variables modified the saved task template")

            exported = run_cli(
                environment, "recipe", "history", "script", first_run_id,
                "--profile", str(profile), "--out", str(script_path),
            )
            require_exit(exported)
            script_text = script_path.read_text(encoding="utf-8")
            for placeholder in ("{{param:query}}", "{{param:area}}"):
                if placeholder not in script_text:
                    raise RuntimeError(f"exported script lost {placeholder!r}")
            for original_value in ("图书馆", "南区", "北区"):
                if original_value in script_text:
                    raise RuntimeError(f"exported script leaked {original_value!r}")
            print("导出脚本保留两个变量占位符，未写入本次运行的中文实值。", flush=True)

            generated = run_command(
                [sys.executable, str(script_path), "--var", "query=市集", "--var", "area=北区"],
                environment, cwd=script_workspace,
            )
            require_exit(generated)
            verify_search(
                script_workspace / "results", RESULT_TITLES[2], "北区", "导出脚本：市集 / 北区"
            )

            legacy_recipe = {
                "name": "smoke-legacy-task",
                "steps": [
                    {"navigate": {"url": f"{base_url}/legacy.html"}},
                    {"fill": {"selector": "#legacy-text", "value": LEGACY_VALUE}},
                    {"click": {"selector": "#submit-button"}},
                    {"wait-for": {"selector": "#confirmation"}},
                    {"extract": {
                        "name": "legacy-result", "selector": "#confirmation",
                        "fields": {"content": "text"},
                    }},
                ],
            }
            legacy_path = workspace / "legacy.yaml"
            legacy_path.write_text(
                yaml.safe_dump(legacy_recipe, allow_unicode=True), encoding="utf-8"
            )
            legacy_output = workspace / "legacy-results"
            legacy = run_cli(
                environment, "recipe", "replay", str(legacy_path),
                "--profile", str(profile), "--out", str(legacy_output),
            )
            require_exit(legacy)
            legacy_rows = json.loads(
                (legacy_output / "legacy-result.json").read_text(encoding="utf-8")
            )
            expected_submissions = [{"text": LEGACY_VALUE}]
            if (
                legacy_rows != [{"content": f"已提交：{LEGACY_VALUE}"}]
                or server.submissions != expected_submissions
                or json.loads(server.receipt_path.read_text(encoding="utf-8"))
                != expected_submissions
            ):
                raise RuntimeError("legacy task without variables did not submit correctly")
            print(f"页面结果（无变量旧任务）：{legacy_rows}; submissions=1", flush=True)

            missing_recipe = deepcopy(legacy_recipe)
            missing_recipe["steps"].insert(
                4, {"fill": {"selector": "#late-input", "value": "{{param:required}}"}}
            )
            missing_path = workspace / "missing-variable.yaml"
            missing_path.write_text(
                yaml.safe_dump(missing_recipe, allow_unicode=True), encoding="utf-8"
            )
            server.reset()
            missing = run_cli(
                environment, "recipe", "replay", str(missing_path),
                "--profile", str(profile), "--out", str(workspace / "missing-results"),
            )
            require_exit(missing, 2)
            diagnostic = missing.stdout + missing.stderr
            if not all(value in diagnostic for value in ("required", "第 5 步", "--var")):
                raise RuntimeError("missing-variable diagnostic omitted the name, step, or remedy")
            verify_no_submission(server, "缺参 CLI（变量位于提交步骤之后）")

            missing_script = run_command(
                [sys.executable, str(script_path), "--var", "query=志愿者"],
                environment, cwd=script_workspace,
            )
            if missing_script.returncode == 0 or not all(
                value in missing_script.stdout + missing_script.stderr
                for value in ("area", "第 3 步", "--var")
            ):
                raise RuntimeError("exported script did not reject its missing variable clearly")
            verify_no_submission(server, "缺参导出脚本")
            print("Real Browser Pilot task-variable smoke test passed.", flush=True)
        finally:
            server.shutdown()
            server.server_close()
            worker.join(timeout=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
