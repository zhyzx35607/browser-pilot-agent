#!/usr/bin/env python3
"""用真实 Chromium 核对已安装的网页提取命令。"""

from __future__ import annotations

import csv
import html
import os
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Iterator
from urllib.parse import urlsplit
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
RECIPE = ROOT / "recipes" / "extract-article.yaml"
TITLE = "CI 恢复烟测：本地文章标题"
BODY = "这段本地正文用于核对真实浏览器提取结果。"


class ArticleHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if urlsplit(self.path).path != "/article":
            self.send_error(404)
            return

        source_url = f"http://127.0.0.1:{self.server.server_port}{self.path}"
        page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{html.escape(TITLE)}</title></head>
<body><table id="article-record"><tbody><tr>
  <td class="title">{html.escape(TITLE)}</td>
  <td class="body">{html.escape(BODY)}</td>
  <td class="source"><a href="{html.escape(source_url, quote=True)}">{html.escape(source_url)}</a></td>
</tr></tbody></table></body></html>""".encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(page)))
        self.end_headers()
        self.wfile.write(page)

    def log_message(self, format: str, *args: object) -> None:
        del format, args


@contextmanager
def serve_fixture() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), ArticleHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    page_url = f"http://127.0.0.1:{server.server_port}/article?fixture=ci-recovery"
    try:
        deadline = time.monotonic() + 5
        while True:
            try:
                with urlopen(page_url, timeout=1) as response:
                    if response.status != 200:
                        raise RuntimeError(f"本地页面返回 HTTP {response.status}")
                    response.read()
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise RuntimeError("等待本地页面服务启动超时")
                time.sleep(0.05)
        yield page_url
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        if thread.is_alive():
            raise RuntimeError("本地页面服务线程未能停止")


def resolve_cli() -> list[str]:
    executable = "browser-pilot.exe" if os.name == "nt" else "browser-pilot"
    candidates = [Path(sys.executable).resolve().parent / executable]
    configured_environment = os.environ.get("UV_PROJECT_ENVIRONMENT")
    if configured_environment:
        environment = Path(configured_environment).expanduser()
        if not environment.is_absolute():
            environment = ROOT / environment
        scripts_dir = "Scripts" if os.name == "nt" else "bin"
        candidates.append(environment / scripts_dir / executable)

    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return [str(candidate)]
    installed_cli = shutil.which("browser-pilot")
    if installed_cli:
        return [installed_cli]
    raise RuntimeError(
        "未找到已安装的 browser-pilot 命令；请按 README.md 安装项目"
    )


def stop_cli_tree(process: subprocess.Popen[str]) -> None:
    """Stop the CLI and any Chromium children if the command times out."""
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            capture_output=True,
            check=False,
        )
        return

    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        try:
            os.killpg(process.pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.05)
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.wait()


def run_cli(command: list[str]) -> None:
    display_command = (
        subprocess.list2cmdline(command) if os.name == "nt" else shlex.join(command)
    )
    print(f"正式 CLI 命令：{display_command}", flush=True)
    process = subprocess.Popen(
        command,
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        start_new_session=(os.name != "nt"),
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0,
    )
    try:
        stdout, stderr = process.communicate(timeout=120)
    except subprocess.TimeoutExpired:
        stop_cli_tree(process)
        stdout, stderr = process.communicate()
        raise RuntimeError(f"browser-pilot extract 等待超时\n{stdout}{stderr}") from None
    finally:
        if os.name != "nt":
            # The CLI normally closes Chromium itself. Remove any browser child
            # left behind after either a successful or failed command.
            stop_cli_tree(process)

    if stdout:
        print(stdout, end="" if stdout.endswith("\n") else "\n")
    if stderr:
        print(stderr, file=sys.stderr, end="" if stderr.endswith("\n") else "\n")
    if process.returncode:
        raise RuntimeError(f"browser-pilot extract 退出码为 {process.returncode}")


def validate_output(output_path: Path, page_url: str) -> None:
    if not output_path.is_file() or output_path.stat().st_size == 0:
        raise RuntimeError("extract 未生成有效的 CSV 文件")
    with output_path.open(encoding="utf-8", newline="") as output_file:
        rows = list(csv.DictReader(output_file))

    expected = [{"title": TITLE, "body": BODY, "source_url": page_url}]
    if rows != expected:
        raise RuntimeError(f"提取结果不符：{rows!r}")
    for artifact in (
        output_path.with_suffix(".png"),
        output_path.with_suffix(".report.md"),
    ):
        if not artifact.is_file() or artifact.stat().st_size == 0:
            raise RuntimeError(f"extract 未生成有效的 {artifact.name}")


def main() -> int:
    if not RECIPE.is_file():
        raise RuntimeError(f"未找到网页提取配方：{RECIPE}")
    temporary_root = Path(os.environ.get("TMPDIR", tempfile.gettempdir())).expanduser()
    if not temporary_root.is_dir() or not os.access(temporary_root, os.W_OK):
        raise RuntimeError("TMPDIR 必须指向已存在且可写的目录")

    with tempfile.TemporaryDirectory(
        prefix="browser-pilot-current-ci-recovery-", dir=temporary_root
    ) as directory:
        output_dir = Path(directory)
        output_path = output_dir / "article.csv"
        profile_dir = output_dir / "profile"
        with serve_fixture() as page_url:
            run_cli(
                [
                    *resolve_cli(),
                    "extract",
                    str(RECIPE),
                    "--url",
                    page_url,
                    "--out",
                    str(output_path),
                    "--profile",
                    str(profile_dir),
                ]
            )
            validate_output(output_path, page_url)

    print("通过：已安装的 browser-pilot extract 使用 Chromium 导出了本地文章。")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        raise SystemExit(f"烟测失败：{exc}") from None
