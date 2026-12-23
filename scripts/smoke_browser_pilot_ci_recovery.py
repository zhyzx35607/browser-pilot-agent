#!/usr/bin/env python3
"""Run a focused Chromium-backed CI recovery smoke through the public CLI."""

from __future__ import annotations

import json
import os
import shlex
import site
import shutil
import subprocess
import sys
import tempfile
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Iterator

import yaml


ROOT = Path(__file__).resolve().parents[1]
EXPECTED_ROWS = [
    {
        "item_id": "SKU-1042",
        "title": "本地恢复验证商品",
        "status": "可发货",
    },
    {
        "item_id": "SKU-1043",
        "title": "Chromium 提取完整性检查",
        "status": "待补货",
    },
]


def fixture_html() -> bytes:
    rows = "".join(
        "<tr>"
        f"<td class=\"item-id\">{row['item_id']}</td>"
        f"<td class=\"title\">{row['title']}</td>"
        f"<td class=\"status\">{row['status']}</td>"
        "</tr>"
        for row in EXPECTED_ROWS
    )
    return f"""<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><title>Browser Pilot CI Recovery</title></head>
<body>
  <main>
    <h1>本地商品清单</h1>
    <table id="recovery-records">
      <thead><tr><th>编号</th><th>商品</th><th>状态</th></tr></thead>
      <tbody>{rows}</tbody>
    </table>
  </main>
</body>
</html>""".encode("utf-8")


@contextmanager
def serve_fixture() -> Iterator[str]:
    page = fixture_html()

    class FixtureHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path != "/records":
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)

        def log_message(self, format: str, *args: object) -> None:
            del format, args

    server = ThreadingHTTPServer(("127.0.0.1", 0), FixtureHandler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/records"
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)
        if worker.is_alive():
            raise RuntimeError("本地 HTML 样例服务未能停止")


def isolated_environment(temporary_directory: Path) -> dict[str, str]:
    environment = os.environ.copy()
    environment.setdefault("PYTHONUSERBASE", site.getuserbase())
    environment["TMPDIR"] = str(temporary_directory)
    environment["TEMP"] = str(temporary_directory)
    environment["TMP"] = str(temporary_directory)
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    environment["BROWSER_PILOT_DATA_DIR"] = str(temporary_directory / "data")
    environment["HOME"] = str(temporary_directory / "home")
    environment["XDG_CONFIG_HOME"] = str(temporary_directory / "config")
    environment["XDG_CACHE_HOME"] = str(temporary_directory / "cache")
    environment["XDG_DATA_HOME"] = str(temporary_directory / "xdg-data")
    environment.setdefault(
        "PLAYWRIGHT_BROWSERS_PATH", str(Path.home() / ".cache" / "ms-playwright")
    )
    project_path = str(ROOT)
    existing_python_path = environment.get("PYTHONPATH")
    environment["PYTHONPATH"] = (
        project_path
        if not existing_python_path
        else os.pathsep.join((project_path, existing_python_path))
    )
    for key in (
        "HOME",
        "XDG_CONFIG_HOME",
        "XDG_CACHE_HOME",
        "XDG_DATA_HOME",
        "BROWSER_PILOT_DATA_DIR",
    ):
        Path(environment[key]).mkdir(parents=True, exist_ok=True)
    return environment


def resolve_cli() -> list[str]:
    executable_name = "browser-pilot.exe" if os.name == "nt" else "browser-pilot"
    candidates = [Path(sys.executable).parent / executable_name]
    configured_environment = os.environ.get("UV_PROJECT_ENVIRONMENT")
    environment_paths = [configured_environment] if configured_environment else []
    environment_paths.append(str(Path(os.environ.get("TMPDIR", tempfile.gettempdir())) / "venv"))
    scripts_directory = "Scripts" if os.name == "nt" else "bin"
    candidates.extend(Path(path) / scripts_directory / executable_name for path in environment_paths)

    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return [str(candidate)]

    installed_cli = shutil.which(executable_name)
    if installed_cli:
        return [installed_cli]
    return [sys.executable, "-m", "browser_pilot.cli"]


def run_cli(
    command: list[str], environment: dict[str, str], workspace: Path
) -> None:
    if command[0] == sys.executable:
        display_command = ["python", "-m", "browser_pilot.cli", *command[3:]]
    else:
        display_command = ["browser-pilot", *command[1:]]
    display_command = [
        "<local-records.yaml>" if value.endswith("local-records.yaml") else value
        for value in display_command
    ]
    display_command = [
        "<local-page>" if value.startswith("http://127.0.0.1:") else value
        for value in display_command
    ]
    display_command = [
        value.replace(str(workspace), "<tmp>") for value in display_command
    ]
    print(f"$ {shlex.join(display_command)}", flush=True)
    result = subprocess.run(
        command,
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )
    print("--- stdout ---", flush=True)
    stdout = result.stdout.replace(str(workspace), "<tmp>")
    print(stdout, end="" if stdout.endswith("\n") else "\n", flush=True)
    print("--- stderr ---", flush=True)
    stderr = result.stderr.replace(str(workspace), "<tmp>")
    print(stderr, end="" if stderr.endswith("\n") else "\n", flush=True)
    print(f"--- exit code: {result.returncode} ---", flush=True)
    if result.returncode:
        raise RuntimeError(f"正式 browser-pilot CLI 执行失败，退出码 {result.returncode}")


def main() -> int:
    temporary_root = Path(os.environ.get("TMPDIR", tempfile.gettempdir())).expanduser()
    if not temporary_root.is_dir() or not os.access(temporary_root, os.W_OK):
        raise RuntimeError(f"TMPDIR 必须是已存在且可写的目录：{temporary_root}")

    with tempfile.TemporaryDirectory(
        prefix="browser-pilot-ci-recovery-", dir=temporary_root
    ) as temporary:
        workspace = Path(temporary)
        recipe_path = workspace / "local-records.yaml"
        output_path = workspace / "records.json"
        profile_path = workspace / "profile"
        recipe = {
            "name": "CI recovery local records",
            "steps": [
                {"navigate": {"url": "{{url}}"}},
                {
                    "extract-table": {
                        "name": "records",
                        "selector": "#recovery-records",
                        "row_selector": "tbody tr",
                        "columns": {
                            "item_id": ".item-id",
                            "title": ".title",
                            "status": ".status",
                        },
                    }
                },
            ],
        }
        recipe_path.write_text(
            yaml.safe_dump(recipe, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        environment = isolated_environment(workspace)

        with serve_fixture() as page_url:
            command = [
                *resolve_cli(),
                "extract",
                str(recipe_path),
                "--url",
                page_url,
                "--out",
                str(output_path),
                "--profile",
                str(profile_path),
            ]
            run_cli(command, environment, workspace)

        if not output_path.is_file():
            raise RuntimeError("正式 CLI 未生成 JSON 提取结果")
        actual_rows = json.loads(output_path.read_text(encoding="utf-8"))
        if actual_rows != EXPECTED_ROWS:
            raise RuntimeError(
                f"提取字段不符：预期 {EXPECTED_ROWS!r}，实际为 {actual_rows!r}"
            )
        print("提取结果：", flush=True)
        print(json.dumps(actual_rows, ensure_ascii=False, indent=2), flush=True)

        for artifact in (workspace / "records.png", workspace / "records.report.md"):
            if not artifact.is_file() or not artifact.stat().st_size:
                raise RuntimeError(f"正式 CLI 未生成非空运行产物：{artifact.name}")

    print("PASS: Chromium + 正式 CLI 已逐字段核对本地 HTML 的 2 行提取结果。")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        raise SystemExit(f"烟测失败：{exc}") from None
