"""运行真实浏览器文章提取 CI 烟测。"""

from __future__ import annotations

import html
import json
import os
import shlex
import shutil
import site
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

import yaml
from playwright.sync_api import ConsoleMessage, Response
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[1]
RECIPE = ROOT / "recipes" / "extract-article.yaml"
TITLE = "CI 恢复烟测：本地文章标题"
BODY = "这段本地正文用于验证真实浏览器完整提取网页内容。"
FIXTURE_PATH = "/article?fixture=ci-recovery"
ARTICLE_ROWS = [
    {"title": TITLE, "body": BODY},
    {"title": "滚动后加载的标题一", "body": "滚动事件触发的第一段延迟正文。"},
    {"title": "滚动后加载的标题二", "body": "滚动事件触发的第二段延迟正文。"},
]
REDACTED_VALUES: set[str] = set()


def register_redacted_path(path: str | Path) -> None:
    path_value = Path(path).expanduser()
    REDACTED_VALUES.add(str(path_value))
    REDACTED_VALUES.add(str(path_value.resolve()))


def register_redacted_value(value: str) -> None:
    if value:
        REDACTED_VALUES.add(value)


for sensitive_path in (
    ROOT,
    Path(sys.executable).parent,
    Path.home(),
    Path(tempfile.gettempdir()),
    Path(os.environ.get("TMPDIR", tempfile.gettempdir())).expanduser(),
):
    register_redacted_path(sensitive_path)


class ArticleHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if urlsplit(self.path).path != "/article":
            self.send_error(404)
            return

        source_url = f"http://127.0.0.1:{self.server.server_port}{self.path}"
        deferred_rows = "".join(
            "<tr>"
            f"<td class=\"title\">{html.escape(row['title'])}</td>"
            f"<td class=\"body\">{html.escape(row['body'])}</td>"
            f"<td class=\"source\"><a href=\"{html.escape(source_url, quote=True)}\">"
            f"{html.escape(source_url)}</a></td>"
            "</tr>"
            for row in ARTICLE_ROWS[1:]
        )
        page = f"""<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><title>{html.escape(TITLE)}</title>
  <style>#viewport {{ height: 50px; overflow-y: auto; }} #article-record td {{ height: 80px; }}</style>
</head>
<body>
  <div id="viewport"><table id="article-record">
    <thead><tr><th>标题</th><th>正文</th><th>来源</th></tr></thead>
    <tbody><tr>
      <td class="title">{html.escape(TITLE)}</td>
      <td class="body">{html.escape(BODY)}</td>
      <td class="source"><a href="{html.escape(source_url, quote=True)}">{html.escape(source_url)}</a></td>
    </tr></tbody>
  </table></div>
  <script>
    let loaded = false;
    document.querySelector("#viewport").addEventListener("scroll", () => {{
      if (loaded) return;
      loaded = true;
      window.requestAnimationFrame(() => {{
        window.requestAnimationFrame(() => {{
          document.querySelector("#article-record tbody").insertAdjacentHTML(
            "beforeend", {json.dumps(deferred_rows, ensure_ascii=False)}
          );
        }});
      }});
    }});
  </script>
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
    register_redacted_value(page_url)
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
        if thread.is_alive():
            raise RuntimeError("本地文章样例服务线程未能停止")


def cli_executable_name() -> str:
    return "browser-pilot.exe" if os.name == "nt" else "browser-pilot"


def cli_environment_bin(environment: str | Path) -> Path:
    environment_path = Path(environment).expanduser()
    if not environment_path.is_absolute():
        environment_path = ROOT / environment_path
    scripts_dir = "Scripts" if os.name == "nt" else "bin"
    return environment_path / scripts_dir / cli_executable_name()


def resolve_cli() -> list[str]:
    candidates = [Path(sys.executable).parent / cli_executable_name()]
    configured_environment = os.environ.get("UV_PROJECT_ENVIRONMENT")
    if configured_environment:
        candidates.append(cli_environment_bin(configured_environment))

    temporary_root = Path(os.environ.get("TMPDIR", tempfile.gettempdir()))
    candidates.append(cli_environment_bin(temporary_root / "venv"))

    for candidate in candidates:
        register_redacted_path(candidate)
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return [str(candidate)]

    installed_cli = shutil.which("browser-pilot")
    if installed_cli:
        register_redacted_path(installed_cli)
        return [installed_cli]

    return [sys.executable, "-m", "browser_pilot.cli"]


def validate_output(
    output_path: Path, expected_source_url: str, article_rows: list[dict[str, str]]
) -> None:
    if not output_path.is_file():
        raise RuntimeError(f"CLI 未写入提取结果：{output_path}")
    try:
        rows = json.loads(output_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(
            f"无法读取有效的 JSON 提取结果 {output_path}：{exc}"
        ) from exc

    expected_rows = [
        {
            "title": row["title"],
            "body": row["body"],
            "source_url": expected_source_url,
        }
        for row in article_rows
    ]
    if rows != expected_rows:
        raise RuntimeError(
            f"提取内容不符：预期 {expected_rows!r}，实际为 {rows!r}"
        )


def validate_with_playwright(page_url: str) -> None:
    expected_rows = [
        {
            "title": row["title"],
            "body": row["body"],
            "source_url": page_url,
        }
        for row in ARTICLE_ROWS
    ]
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                console_messages: list[ConsoleMessage] = []
                page_errors: list[PlaywrightError] = []
                responses: list[Response] = []
                page.on("console", lambda message: console_messages.append(message))
                page.on("pageerror", lambda error: page_errors.append(error))
                page.on("response", lambda response: responses.append(response))
                response = page.goto(page_url, wait_until="load", timeout=15_000)
                if response is None or response.status != 200:
                    status = response.status if response is not None else "无响应"
                    raise RuntimeError(f"Playwright 打开本地页面失败：HTTP {status}")
                if page.title() != TITLE:
                    raise RuntimeError(
                        f"浏览器标题不符：预期 {TITLE!r}，实际为 {page.title()!r}"
                    )

                page.locator("#viewport").evaluate(
                    "element => { element.scrollTop = element.scrollHeight; }"
                )
                page.wait_for_function(
                    "document.querySelectorAll('#article-record tbody tr').length === 3",
                    timeout=5_000,
                )
                browser_rows = page.locator("#article-record tbody tr").evaluate_all(
                    "rows => rows.map(row => ({"
                    "title: row.querySelector('.title').innerText.trim(),"
                    "body: row.querySelector('.body').innerText.trim(),"
                    "source_url: row.querySelector('.source a').href"
                    "}))"
                )
                if browser_rows != expected_rows:
                    raise RuntimeError(
                        "Playwright 浏览器读取的标题、正文或链接不符："
                        f"预期 {expected_rows!r}，实际为 {browser_rows!r}"
                    )
                browser_errors = [
                    f"控制台错误：{message.text}"
                    for message in console_messages
                    if message.type == "error"
                ]
                browser_errors.extend(f"页面脚本异常：{error}" for error in page_errors)
                browser_errors.extend(
                    f"服务器错误：HTTP {response.status} {response.url}"
                    for response in responses
                    if response.status >= 500
                )
                if browser_errors:
                    raise RuntimeError(
                        "Playwright 浏览器检测到异常：\n" + "\n".join(browser_errors)
                    )
            finally:
                browser.close()
    except PlaywrightError as exc:
        raise RuntimeError(f"Playwright Chromium 核验失败：{exc}") from exc

    print("Playwright Chromium 已核对标题、正文、链接和滚动加载内容。")


def recipe_contents() -> str:
    recipe = yaml.safe_load(RECIPE.read_text(encoding="utf-8"))
    recipe["steps"][1]["extract-table"]["lazy_load"] = {
        "scroll": True,
        "scroll_selector": "#viewport",
        "wait_ms": 200,
        "max_scrolls": 4,
    }
    return yaml.safe_dump(recipe, allow_unicode=True, sort_keys=False)


def isolated_environment(temporary_directory: Path, profile_dir: Path) -> dict[str, str]:
    environment = os.environ.copy()
    environment.setdefault("PYTHONUSERBASE", site.getuserbase())
    home_dir = temporary_directory / "home"
    xdg_config_dir = temporary_directory / "config"
    xdg_cache_dir = temporary_directory / "cache"
    xdg_data_dir = temporary_directory / "data"
    for directory in (home_dir, xdg_config_dir, xdg_cache_dir, xdg_data_dir):
        directory.mkdir(parents=True, exist_ok=True)

    environment.update(
        {
            "TMPDIR": str(temporary_directory),
            "TEMP": str(temporary_directory),
            "TMP": str(temporary_directory),
            "HOME": str(home_dir),
            "USERPROFILE": str(home_dir),
            "APPDATA": str(xdg_config_dir),
            "LOCALAPPDATA": str(xdg_cache_dir),
            "XDG_CONFIG_HOME": str(xdg_config_dir),
            "XDG_CACHE_HOME": str(xdg_cache_dir),
            "XDG_DATA_HOME": str(xdg_data_dir),
            "BROWSER_PILOT_DATA_DIR": str(xdg_data_dir / "browser-pilot"),
            "BROWSER_PILOT_PROFILE": str(profile_dir),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
    )
    environment.setdefault(
        "PLAYWRIGHT_BROWSERS_PATH", str(Path.home() / ".cache" / "ms-playwright")
    )
    return environment


def sanitize_log_text(text: str, redacted_values: list[str] | set[str]) -> str:
    values_to_redact = sorted(
        (value for value in redacted_values if value), key=len, reverse=True
    )
    for value in values_to_redact:
        text = text.replace(value, "<已隐藏>")
    return text


def print_artifact_summary(output_dir: Path, result_dir: Path) -> None:
    artifact_files = sorted(
        (path for path in result_dir.rglob("*") if path.is_file()),
        key=lambda path: path.as_posix(),
    )
    print(f"产物清单（{result_dir.name}）：", flush=True)
    if not artifact_files:
        print("- <空>", flush=True)
        return
    for artifact in artifact_files:
        relative_path = artifact.relative_to(output_dir)
        print(f"- {relative_path}（{artifact.stat().st_size} 字节）", flush=True)


def run_cli(
    command: list[str], environment: dict[str, str], redacted_values: list[str] | set[str]
) -> None:
    command_arguments = (
        command[3:]
        if command[:3] == [sys.executable, "-m", "browser_pilot.cli"]
        else command[1:]
    )
    display_command = ["browser-pilot", *command_arguments]
    print(
        f"$ {sanitize_log_text(shlex.join(display_command), redacted_values)}",
        flush=True,
    )
    try:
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
    except subprocess.TimeoutExpired as exc:
        safe_command = sanitize_log_text(shlex.join(display_command), redacted_values)
        raise RuntimeError(f"命令等待超时：{safe_command}") from exc
    for stream_name, stream in (
        ("stdout", result.stdout),
        ("stderr", result.stderr),
    ):
        print(f"--- {stream_name} ---", flush=True)
        if stream:
            stream = sanitize_log_text(stream, redacted_values)
            print(stream, end="" if stream.endswith("\n") else "\n", flush=True)
        else:
            print("<空>", flush=True)
    print(f"--- exit code: {result.returncode} ---", flush=True)
    if result.returncode:
        safe_command = sanitize_log_text(shlex.join(display_command), redacted_values)
        raise RuntimeError(f"命令失败：{safe_command}（退出码 {result.returncode}）")


def main() -> int:
    temporary_root = Path(os.environ.get("TMPDIR", tempfile.gettempdir())).expanduser()
    register_redacted_path(temporary_root)
    if not temporary_root.is_dir() or not os.access(temporary_root, os.W_OK):
        raise RuntimeError(f"TMPDIR 必须是已存在且可写的目录：{temporary_root}")
    temporary_root = temporary_root.resolve()
    register_redacted_path(temporary_root)
    if not RECIPE.is_file():
        raise RuntimeError(f"仓库中的提取配方不存在：{RECIPE}")
    cli = resolve_cli()

    with tempfile.TemporaryDirectory(
        prefix="browser-pilot-extract-ci-recovery-", dir=temporary_root
    ) as temporary_directory:
        output_dir = Path(temporary_directory)
        register_redacted_path(output_dir)
        lazy_recipe_path = output_dir / "extract-article-lazy.yaml"
        profile_dir = output_dir / "profile"
        profile_dir.mkdir()
        lazy_recipe_path.write_text(recipe_contents(), encoding="utf-8")
        environment = isolated_environment(output_dir, profile_dir)

        with serve_fixture() as page_url:
            validate_with_playwright(page_url)
            redacted_values = set(REDACTED_VALUES)
            for recipe_path, article_rows in (
                (RECIPE, ARTICLE_ROWS[:1]),
                (lazy_recipe_path, ARTICLE_ROWS),
            ):
                result_dir = output_dir / recipe_path.stem
                result_dir.mkdir()
                recipe_output_path = result_dir / "recipe-replay.json"
                extract_output_path = result_dir / "extract.json"
                recipe_command = [
                    *cli,
                    "recipe",
                    "replay",
                    str(recipe_path),
                    "--url",
                    page_url,
                    "--out",
                    str(result_dir / "recipe-artifacts"),
                    "--export",
                    str(recipe_output_path),
                    "--profile",
                    str(profile_dir),
                ]
                print(f"执行真实配方回放：browser-pilot recipe replay {recipe_path.name}")
                run_cli(recipe_command, environment, redacted_values)
                validate_output(recipe_output_path, page_url, article_rows)

                extract_command = [
                    *cli,
                    "extract",
                    str(recipe_path),
                    "--url",
                    page_url,
                    "--out",
                    str(extract_output_path),
                    "--profile",
                    str(profile_dir),
                ]
                print(f"执行真实提取命令：browser-pilot extract {recipe_path.name}")
                run_cli(extract_command, environment, redacted_values)
                validate_output(extract_output_path, page_url, article_rows)

                recipe_rows = json.loads(recipe_output_path.read_text(encoding="utf-8"))
                extract_rows = json.loads(extract_output_path.read_text(encoding="utf-8"))
                if recipe_rows != extract_rows:
                    raise RuntimeError(
                        "配方回放与 extract 的导出结果不一致："
                        f"{recipe_rows!r} != {extract_rows!r}"
                    )
                print(f"已逐字段核对 {len(article_rows)} 行提取结果。")
                print_artifact_summary(output_dir, result_dir)

    print("已通过真实 Chromium 核对配方回放与 extract 的标题、正文和来源网址。")
    return 0


if __name__ == "__main__":
    try:
        exit_code = main()
    except Exception as exc:
        safe_message = sanitize_log_text(str(exc), REDACTED_VALUES)
        raise SystemExit(f"烟测失败：{safe_message}") from None
    raise SystemExit(exit_code)
