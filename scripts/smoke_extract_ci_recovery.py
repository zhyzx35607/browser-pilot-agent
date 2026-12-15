"""运行真实浏览器文章提取 CI 烟测。"""

from __future__ import annotations

import html
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
RECIPE = ROOT / "recipes" / "extract-article.yaml"
TITLE = "CI 恢复烟测：本地文章标题"
BODY = "这段本地正文用于验证真实浏览器完整提取网页内容。"
FIXTURE_PATH = "/article?fixture=ci-recovery"


class ArticleHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if urlsplit(self.path).path != "/article":
            self.send_error(404)
            return

        source_url = f"http://127.0.0.1:{self.server.server_port}{self.path}"
        page = f"""<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><title>{html.escape(TITLE)}</title></head>
<body>
  <table id="article-record">
    <thead><tr><th>标题</th><th>正文</th><th>来源</th></tr></thead>
    <tbody><tr>
      <td class="title">{html.escape(TITLE)}</td>
      <td class="body">{html.escape(BODY)}</td>
      <td class="source"><a href="{html.escape(source_url, quote=True)}">{html.escape(source_url)}</a></td>
    </tr></tbody>
  </table>
</body>
</html>""".encode()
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
    page_url = f"http://127.0.0.1:{server.server_port}{FIXTURE_PATH}"
    try:
        deadline = time.monotonic() + 5
        while True:
            try:
                with urlopen(page_url, timeout=1) as response:
                    if response.status != 200:
                        raise RuntimeError(f"本地文章样例返回 HTTP {response.status}")
                    response.read()
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise RuntimeError("等待本地文章样例启动超时")
                time.sleep(0.05)
        yield page_url
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def cli_executable_name() -> str:
    return "browser-pilot.exe" if os.name == "nt" else "browser-pilot"


def cli_environment_bin(environment: str | Path) -> Path:
    environment_path = Path(environment).expanduser()
    if not environment_path.is_absolute():
        environment_path = ROOT / environment_path
    scripts_dir = "Scripts" if os.name == "nt" else "bin"
    return environment_path / scripts_dir / cli_executable_name()


def resolve_cli() -> str:
    candidates = [Path(sys.executable).parent / cli_executable_name()]
    configured_environment = os.environ.get("UV_PROJECT_ENVIRONMENT")
    if configured_environment:
        candidates.append(cli_environment_bin(configured_environment))

    temporary_root = Path(os.environ.get("TMPDIR", tempfile.gettempdir()))
    candidates.append(cli_environment_bin(temporary_root / "venv"))

    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)

    installed_cli = shutil.which("browser-pilot")
    if installed_cli:
        return installed_cli

    searched = "\n".join(f"  - {candidate}" for candidate in candidates)
    raise RuntimeError(f"找不到 browser-pilot 可执行文件，已检查以下位置：\n{searched}\n  - PATH")


def validate_output(output_path: Path, expected_source_url: str) -> None:
    if not output_path.is_file():
        raise RuntimeError(f"CLI 未写入提取结果：{output_path}")
    try:
        rows = json.loads(output_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(
            f"无法读取有效的 JSON 提取结果 {output_path}：{exc}"
        ) from exc

    if not isinstance(rows, list) or len(rows) != 1:
        raise RuntimeError(f"预期恰好提取一行，实际结果为：{rows!r}")
    expected = {
        "title": TITLE,
        "body": BODY,
        "source_url": expected_source_url,
    }
    if rows[0] != expected:
        raise RuntimeError(f"提取内容不符：预期 {expected!r}，实际为 {rows[0]!r}")


def run_cli(command: list[str], environment: dict[str, str]) -> None:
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
    if result.returncode:
        raise RuntimeError(
            f"命令退出码为 {result.returncode}：{command!r}\n"
            f"标准输出：\n{result.stdout}\n标准错误：\n{result.stderr}"
        )


def main() -> int:
    temporary_root = Path(os.environ.get("TMPDIR", tempfile.gettempdir())).expanduser()
    if not temporary_root.is_dir() or not os.access(temporary_root, os.W_OK):
        raise RuntimeError(f"TMPDIR 必须是已存在且可写的目录：{temporary_root}")
    temporary_root = temporary_root.resolve()
    if not RECIPE.is_file():
        raise RuntimeError(f"仓库中的提取配方不存在：{RECIPE}")

    environment = os.environ.copy()
    environment["TMPDIR"] = str(temporary_root)
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    environment.setdefault(
        "PLAYWRIGHT_BROWSERS_PATH", str(Path.home() / ".cache" / "ms-playwright")
    )
    cli = resolve_cli()

    with tempfile.TemporaryDirectory(
        prefix="browser-pilot-extract-ci-recovery-", dir=temporary_root
    ) as temporary_directory:
        output_dir = Path(temporary_directory)
        recipe_output_path = output_dir / "recipe-replay.json"
        extract_output_path = output_dir / "extract.json"
        profile_dir = output_dir / "profile"
        artifacts_dir = output_dir / "recipe-artifacts"
        profile_dir.mkdir()

        with serve_fixture() as page_url:
            recipe_command = [
                cli,
                "recipe",
                "replay",
                str(RECIPE),
                "--url",
                page_url,
                "--out",
                str(artifacts_dir),
                "--export",
                str(recipe_output_path),
                "--profile",
                str(profile_dir),
            ]
            print("执行真实配方回放：browser-pilot recipe replay")
            run_cli(recipe_command, environment)
            validate_output(recipe_output_path, page_url)

            extract_command = [
                cli,
                "extract",
                str(RECIPE),
                "--url",
                page_url,
                "--out",
                str(extract_output_path),
                "--profile",
                str(profile_dir),
            ]
            print("执行真实提取命令：browser-pilot extract")
            run_cli(extract_command, environment)
            validate_output(extract_output_path, page_url)

            recipe_rows = json.loads(recipe_output_path.read_text(encoding="utf-8"))
            extract_rows = json.loads(extract_output_path.read_text(encoding="utf-8"))
            if recipe_rows != extract_rows:
                raise RuntimeError(
                    "配方回放与 extract 的导出结果不一致："
                    f"{recipe_rows!r} != {extract_rows!r}"
                )

    print("已通过真实 Chromium 核对配方回放与 extract 的标题、正文和来源网址。")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        raise SystemExit(f"烟测失败：{exc}") from exc
