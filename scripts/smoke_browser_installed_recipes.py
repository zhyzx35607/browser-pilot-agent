#!/usr/bin/env python3
"""从源码构建并隔离安装 wheel，用现有 Chromium 验证随包配方。"""

from __future__ import annotations

import csv
import html
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Iterator, Sequence
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[1]
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
LINKS_TITLE = "安装包验收：中文链接"
ARTICLE_TITLE = "安装包验收：中文文章"
ARTICLE_BODY = '仅使用本地页面验证正文，包含中文、逗号, 和"引号"。'
HELP = """用法：python scripts/smoke_browser_installed_recipes.py

构建真实 wheel，在新的虚拟环境中非可编辑安装，再从含中文与空格的外部目录
运行正式 browser-pilot 命令。仅访问临时 127.0.0.1 HTTP 页面，复用已安装的
Playwright Chromium，绝不下载浏览器。依赖缺失时 pip 可以安装 Python 依赖。
环境、Python 依赖缓存、日志、截图和结果均保留在 $TMPDIR（未设置时使用
系统临时目录）；Chromium 复用现有浏览器缓存，不迁移至临时目录。

选项：
  -h, --help  显示此帮助并退出
"""

PROVENANCE_CODE = """
import importlib
import importlib.metadata
import json
import os
import sys
from pathlib import Path

environment = Path(sys.argv[1]).resolve()
forbidden_roots = [Path(value).resolve() for value in sys.argv[2:]]
if Path(sys.prefix).resolve() != environment or sys.prefix == sys.base_prefix:
    raise RuntimeError("没有使用新建的隔离虚拟环境")
for entry in sys.path:
    import_path = Path(entry).resolve()
    if any(import_path.is_relative_to(root) for root in forbidden_roots):
        raise RuntimeError(f"发现源码导入路径：{import_path}")
    if not import_path.is_relative_to(environment) and any(
        part.casefold() in {"site-packages", "dist-packages"}
        for path in (Path(entry), import_path) for part in path.parts
    ):
        raise RuntimeError(f"发现隔离虚拟环境外的依赖导入路径：{import_path}")
modules = {}
for name in (
    "browser_pilot", "browser_pilot.cli", "browser_pilot.runner", "browser_pilot.demo",
    "playwright", "playwright.sync_api", "greenlet", "yaml", "PIL",
):
    module_path = Path(importlib.import_module(name).__file__).resolve()
    if not module_path.is_relative_to(environment):
        raise RuntimeError(f"模块不在隔离虚拟环境中：{name} -> {module_path}")
    modules[name] = str(module_path)
distributions = {}
for name in ("browser-pilot", "playwright", "greenlet", "PyYAML", "Pillow"):
    distribution = importlib.metadata.distribution(name)
    distribution_root = Path(distribution.locate_file("")).resolve()
    if not distribution_root.is_relative_to(environment):
        raise RuntimeError(f"发行包不在隔离虚拟环境中：{name} -> {distribution_root}")
    metadata_paths = [
        Path(distribution.locate_file(path)).resolve()
        for path in distribution.files or ()
        if path.name == "METADATA" and path.parent.name.endswith(".dist-info")
    ]
    if not metadata_paths:
        raise RuntimeError(f"未找到发行包元数据文件：{name}")
    for metadata_path in metadata_paths:
        if not metadata_path.is_relative_to(environment):
            raise RuntimeError(f"发行包元数据不在隔离虚拟环境中：{name} -> {metadata_path}")
    distributions[name] = {
        "root": str(distribution_root),
        "metadata": [str(path) for path in metadata_paths],
    }
distribution = importlib.metadata.distribution("browser-pilot")
direct_url = json.loads(distribution.read_text("direct_url.json") or "{}")
if direct_url.get("dir_info", {}).get("editable") or "archive_info" not in direct_url:
    raise RuntimeError(f"安装来源不是非可编辑 wheel：{direct_url}")
if not direct_url.get("url", "").endswith(".whl"):
    raise RuntimeError(f"安装来源不是 wheel 文件：{direct_url}")
from playwright.sync_api import sync_playwright

with sync_playwright() as playwright:
    chromium = Path(playwright.chromium.executable_path).resolve()
if not chromium.is_file():
    raise RuntimeError(f"未找到现有 Chromium，烟测不会下载浏览器：{chromium}")
browser_cache = os.environ["PLAYWRIGHT_BROWSERS_PATH"]
if browser_cache != "0" and not chromium.is_relative_to(Path(browser_cache).resolve()):
    raise RuntimeError(f"Chromium 不在指定的现有浏览器目录中：{chromium}")
print(json.dumps({
    "python": sys.executable,
    "prefix": sys.prefix,
    "modules": modules,
    "distribution_root": distributions["browser-pilot"]["root"],
    "distributions": distributions,
    "direct_url": direct_url,
    "sys_path": sys.path,
    "chromium": str(chromium),
    "browser_cache": browser_cache,
}, ensure_ascii=False, indent=2))
"""


def require(condition: object, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def browser_cache_path() -> str:
    configured = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if configured == "0":
        return configured
    if configured:
        return str(Path(configured).expanduser().resolve())
    if sys.platform == "darwin":
        cache = Path.home() / "Library" / "Caches"
    elif os.name == "nt":
        cache = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
    else:
        cache = Path(os.environ.get("XDG_CACHE_HOME", str(Path.home() / ".cache")))
    return str((cache / "ms-playwright").expanduser().resolve())


def isolated_environment(workspace: Path, browser_cache: str) -> dict[str, str]:
    environment = os.environ.copy()
    for name in list(environment):
        if name.startswith("BROWSER_PILOT_") or name in {
            "PYTHONPATH", "PYTHONHOME", "PYTHONUSERBASE", "PYTHONSTARTUP",
            "PIP_TARGET", "PIP_PREFIX", "PIP_USER", "PIP_REQUIREMENT", "PIP_CONSTRAINT",
            "PIP_NO_DEPS", "PIP_NO_BUILD_ISOLATION", "UV_PROJECT_ENVIRONMENT",
        }:
            environment.pop(name)
    paths = {
        "HOME": workspace / "home",
        "USERPROFILE": workspace / "home",
        "TMPDIR": workspace / "tmp",
        "TMP": workspace / "tmp",
        "TEMP": workspace / "tmp",
        "XDG_CACHE_HOME": workspace / "cache",
        "XDG_CONFIG_HOME": workspace / "config",
        "XDG_DATA_HOME": workspace / "data",
        "XDG_STATE_HOME": workspace / "state",
        "PIP_CACHE_DIR": workspace / "cache" / "pip",
        "UV_CACHE_DIR": workspace / "cache" / "uv",
        "BROWSER_PILOT_PROFILE": workspace / "profiles" / "default",
    }
    for name, path in paths.items():
        path.mkdir(parents=True, exist_ok=True)
        environment[name] = str(path)
    binary_dir = workspace / "venv" / ("Scripts" if os.name == "nt" else "bin")
    environment.update({
        "VIRTUAL_ENV": str(workspace / "venv"),
        "PATH": str(binary_dir) + os.pathsep + environment.get("PATH", ""),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        "PYTHONUTF8": "1",
        "PLAYWRIGHT_BROWSERS_PATH": browser_cache,
        "PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD": "1",
        "PIP_CONFIG_FILE": os.devnull,
        "PIP_DISABLE_PIP_VERSION_CHECK": "1",
        "PIP_NO_INPUT": "1",
    })
    return environment


class CommandLog:
    def __init__(self, workspace: Path, cwd: Path, environment: dict[str, str]) -> None:
        self.directory = workspace / "logs"
        self.directory.mkdir()
        self.cwd = cwd
        self.environment = environment
        self.count = 0

    def run(
        self, label: str, arguments: Sequence[str | Path], *, timeout: int = 180
    ) -> subprocess.CompletedProcess[str]:
        self.count += 1
        stem = f"{self.count:02d}-{label}"
        stdout_path = self.directory / f"{stem}.stdout.log"
        stderr_path = self.directory / f"{stem}.stderr.log"
        metadata_path = self.directory / f"{stem}.command.json"
        argv = [str(argument) for argument in arguments]
        metadata: dict[str, object] = {
            "argv": argv,
            "cwd": str(self.cwd),
            "stdout": str(stdout_path),
            "stderr": str(stderr_path),
            "timeout_seconds": timeout,
            "environment": {
                name: self.environment[name]
                for name in (
                    "HOME", "TMPDIR", "XDG_CACHE_HOME", "PIP_CACHE_DIR", "UV_CACHE_DIR",
                    "PLAYWRIGHT_BROWSERS_PATH", "PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD",
                    "BROWSER_PILOT_PROFILE", "PYTHONNOUSERSITE",
                )
            },
        }
        write_json(metadata_path, metadata)
        print(f"[{self.count:02d}] {label}；日志：{metadata_path}", flush=True)
        started = time.monotonic()
        process: subprocess.Popen[bytes] | None = None
        try:
            with stdout_path.open("wb") as stdout, stderr_path.open("wb") as stderr:
                process = subprocess.Popen(
                    argv,
                    cwd=self.cwd,
                    env=self.environment,
                    stdout=stdout,
                    stderr=stderr,
                    start_new_session=os.name == "posix",
                )
                try:
                    process.wait(timeout=timeout)
                except BaseException:
                    if os.name == "posix":
                        os.killpg(process.pid, signal.SIGTERM)
                    else:
                        process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        if os.name == "posix":
                            os.killpg(process.pid, signal.SIGKILL)
                        else:
                            process.kill()
                        process.wait()
                    raise
        except BaseException as error:
            metadata["error"] = str(error)
            raise
        finally:
            metadata["returncode"] = process.returncode if process is not None else None
            metadata["elapsed_seconds"] = round(time.monotonic() - started, 3)
            write_json(metadata_path, metadata)
        result = subprocess.CompletedProcess(
            argv,
            process.returncode,
            stdout_path.read_text(encoding="utf-8", errors="replace"),
            stderr_path.read_text(encoding="utf-8", errors="replace"),
        )
        require(
            result.returncode == 0,
            f"{label}失败，退出码 {result.returncode}。完整命令和日志：{metadata_path}\n"
            f"标准输出末尾：\n{result.stdout[-6000:]}\n标准错误末尾：\n{result.stderr[-6000:]}",
        )
        return result


def install_wheel(workspace: Path, commands: CommandLog) -> tuple[Path, Path]:
    source_copy = workspace / "build-source"
    print("复制源码到临时构建目录，不在仓库生成构建文件。", flush=True)
    shutil.copytree(
        ROOT,
        source_copy,
        ignore=shutil.ignore_patterns(
            ".git", ".worktrees", ".venv", "venv", "__pycache__", ".pytest_cache",
            ".mypy_cache", ".ruff_cache", ".cache", "build", "dist", "*.egg-info",
            "*.pyc", "*.pyo", "*.whl",
        ),
    )
    environment = workspace / "venv"
    binary_dir = environment / ("Scripts" if os.name == "nt" else "bin")
    python = binary_dir / ("python.exe" if os.name == "nt" else "python")
    executable = binary_dir / ("browser-pilot.exe" if os.name == "nt" else "browser-pilot")
    commands.run("创建隔离虚拟环境", [sys.executable, "-m", "venv", environment])
    site_result = commands.run(
        "确认隔离安装目录",
        [python, "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
    )
    site_packages = Path(site_result.stdout.strip())
    require(site_packages.is_relative_to(environment), f"安装目录不在隔离环境中：{site_packages}")
    wheel_dir = workspace / "wheels"
    wheel_dir.mkdir()
    commands.run(
        "构建真实wheel",
        [python, "-m", "pip", "wheel", "--no-deps", "--wheel-dir", wheel_dir, source_copy],
        timeout=600,
    )
    wheels = list(wheel_dir.glob("browser_pilot-*.whl"))
    require(len(wheels) == 1, f"预期一个构建后的 wheel，实际找到：{wheels}")
    wheel = wheels[0]
    commands.run(
        "隔离安装wheel及其依赖",
        [python, "-m", "pip", "install", "--force-reinstall", "--no-compile", wheel],
        timeout=600,
    )
    require(executable.is_file(), f"未生成正式命令入口：{executable}")
    provenance = commands.run(
        "校验安装来源与现有Chromium",
        [python, "-c", PROVENANCE_CODE, environment, ROOT, source_copy],
    )
    write_json(workspace / "provenance.json", json.loads(provenance.stdout))
    return environment, executable


class FixtureHandler(SimpleHTTPRequestHandler):
    def __init__(self, *arguments: object, log_path: Path, **keywords: object) -> None:
        self.log_path = log_path
        super().__init__(*arguments, **keywords)

    def log_message(self, format: str, *arguments: object) -> None:
        with self.log_path.open("a", encoding="utf-8") as log:
            log.write(f"{self.log_date_time_string()} {format % arguments}\n")


@contextmanager
def fixture_site(workspace: Path) -> Iterator[tuple[str, list[dict[str, str]]]]:
    directory = workspace / "fixtures"
    directory.mkdir()
    handler = partial(
        FixtureHandler, directory=str(directory), log_path=workspace / "logs" / "fixture-http.log"
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    base_url = f"http://127.0.0.1:{server.server_port}"
    rows = [
        {"text": '中文链接，包含逗号, 和"引号"', "href": f"{base_url}/article.html"},
        {"text": "第二个本地链接", "href": f"{base_url}/links.html#ready"},
    ]
    try:
        links = "".join(
            f'<p><a href="{html.escape(row["href"], quote=True)}">'
            f'{html.escape(row["text"])}</a></p>'
            for row in rows
        )
        (directory / "links.html").write_text(
            '<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
            f'<title>{LINKS_TITLE}</title><body><h1 id="ready">本地链接</h1>{links}</body></html>',
            encoding="utf-8",
        )
        (directory / "article.html").write_text(
            '<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
            f'<title>{ARTICLE_TITLE}</title><body><h1>本地文章</h1>'
            '<table id="article-record"><tbody><tr>'
            f'<td class="title">{ARTICLE_TITLE}</td>'
            f'<td class="body">{html.escape(ARTICLE_BODY)}</td>'
            f'<td class="source"><a href="{base_url}/article.html">原始文章</a></td>'
            '</tr></tbody></table></body></html>',
            encoding="utf-8",
        )
        thread.start()
        print(f"本地 HTTP 夹具已启动：{base_url}", flush=True)
        yield base_url, rows
    finally:
        if thread.ident is not None:
            server.shutdown()
        server.server_close()
        if thread.ident is not None:
            thread.join(timeout=5)
            require(not thread.is_alive(), "本地 HTTP 服务器未能正常关闭")


def verify_rows(path: Path, expected: list[dict[str, str]]) -> None:
    require(path.is_file(), f"缺少提取结果：{path}")
    if path.suffix == ".json":
        actual = json.loads(path.read_text(encoding="utf-8"))
    else:
        with path.open(encoding="utf-8-sig", newline="") as source:
            reader = csv.DictReader(source)
            require(reader.fieldnames == list(expected[0]), f"CSV 列名或顺序不正确：{path}")
            actual = list(reader)
    require(actual == expected, f"提取内容不正确：{path}\n预期：{expected!r}\n实际：{actual!r}")


def verify_png(path: Path) -> None:
    require(path.is_file(), f"缺少浏览器截图：{path}")
    with path.open("rb") as screenshot:
        require(screenshot.read(8) == PNG_SIGNATURE, f"浏览器截图不是有效的 PNG：{path}")


def verify_run(
    output: Path,
    environment: Path,
    *,
    recipe: str,
    filename: str,
    title: str,
    url: str | None,
    actions: list[str],
    artifacts: Sequence[str],
    report_name: str = "report.md",
) -> dict[str, object]:
    records = list((output / "runs").glob("*/run.json"))
    require(len(records) == 1, f"运行记录数量不正确：{output}，找到 {len(records)} 份")
    record_path = records[0]
    record = json.loads(record_path.read_text(encoding="utf-8"))
    require(isinstance(record, dict), f"运行记录不是 JSON 对象：{record_path}")
    for key, expected in {
        "recipe": recipe, "status": "success", "recipe_status": "success",
        "page_title": title, "error": None,
    }.items():
        require(record.get(key) == expected, f"运行记录字段 {key} 不正确：{record_path}")
    require(record_path.parent.name == record.get("run_id"), f"运行记录 ID 不正确：{record_path}")
    if url is not None:
        require(record.get("url") == url, f"页面最终网址不正确：{record_path}")
    recipe_path = Path(str(record.get("recipe_path", ""))).resolve()
    require(
        recipe_path.is_file() and recipe_path.is_relative_to(environment) and recipe_path.name == filename,
        f"运行没有使用安装包内的配方：{recipe_path}",
    )
    steps = record.get("steps")
    require(
        isinstance(steps, list)
        and all(isinstance(step, dict) and step.get("status") == "success" for step in steps)
        and [step.get("action") for step in steps] == actions,
        f"运行步骤未全部按预期成功：{record_path}",
    )
    archived = record.get("artifacts")
    require(isinstance(archived, list) and archived, f"运行记录缺少归档产物：{record_path}")
    for name in artifacts:
        require(name in archived, f"运行记录缺少产物 {name}：{record_path}")
        require((output / name).is_file(), f"原始产物不存在：{output / name}")
    for name in archived:
        require(isinstance(name, str), f"归档产物引用不是字符串：{record_path}")
        archive_path = (record_path.parent / name).resolve()
        require(
            archive_path.is_relative_to(record_path.parent) and archive_path.is_file(),
            f"归档产物不存在或越出运行目录：{archive_path}",
        )
        if archive_path.suffix.lower() == ".png":
            verify_png(archive_path)
    for step in steps:
        references = [*step.get("artifacts", [])]
        if step.get("screenshot"):
            references.append(step["screenshot"])
        require(all(name in archived for name in references), f"步骤产物没有归档：{record_path}")
    report = (output / report_name).read_text(encoding="utf-8")
    require(record.get("report") == report_name, f"运行记录的报告引用不正确：{record_path}")
    for expected_text in (f"# Browser Pilot run: {recipe}", f"- Page: {record['url']}"):
        require(expected_text in report, f"执行报告缺少 {expected_text!r}：{output / report_name}")
    for screenshot in output.glob("*.png"):
        verify_png(screenshot)
    return record


def exercise_cli(workspace: Path, commands: CommandLog, environment: Path, executable: Path) -> None:
    help_result = commands.run("中文命令帮助", [executable, "--help"])
    require("用法" in help_result.stdout and "选项" in help_result.stdout, "正式命令未提供中文帮助")
    outputs = workspace / "outputs"
    outputs.mkdir()
    with fixture_site(workspace) as (base_url, link_rows):
        links_url = f"{base_url}/links.html"
        article_url = f"{base_url}/article.html"
        article_rows = [{"title": ARTICLE_TITLE, "body": ARTICLE_BODY, "source_url": article_url}]
        for label, target, replay in (
            ("run链接内置名称", "collect-links", False),
            ("replay链接兼容路径", "recipes/collect-links.yaml", True),
            ("run文章兼容路径", "recipes/extract-article.yaml", False),
            ("replay文章内置名称", "extract-article", True),
        ):
            output = outputs / label
            is_links = "链接" in label
            url = links_url if is_links else article_url
            arguments: list[str | Path] = [executable, "recipe", "replay"] if replay else [executable, "run"]
            arguments.extend([target, "--url", url, "--out", output])
            if replay:
                arguments.extend(["--profile", workspace / "profiles" / label])
            result = commands.run(label, arguments)
            require(
                ("任务配方已完成" if replay else "已完成配方") in result.stdout,
                f"{label}缺少中文成功摘要",
            )
            data_name = "links" if is_links else "article"
            data_suffixes = ("csv", "json") if is_links else ("csv",)
            expected_files = [f"{data_name}.{suffix}" for suffix in data_suffixes]
            for name in expected_files:
                verify_rows(output / name, link_rows if is_links else article_rows)
            verify_run(
                output, environment,
                recipe="collected-links" if is_links else "article",
                filename="collect-links.yaml" if is_links else "extract-article.yaml",
                title=LINKS_TITLE if is_links else ARTICLE_TITLE,
                url=url,
                actions=["navigate", "wait-for", "extract", "screenshot"] if is_links else ["navigate", "extract-table"],
                artifacts=[*expected_files, "page.png" if is_links else "article-final.png", "report.md"],
            )
        for suffix, target in (("json", "extract-article"), ("csv", "recipes/extract-article.yaml")):
            output = outputs / f"extract-{suffix}"
            result_path = output / f"result.{suffix}"
            commands.run(
                f"extract文章{suffix.upper()}",
                [executable, "extract", target, "--url", article_url, "--out", result_path],
            )
            verify_rows(result_path, article_rows)
            verify_run(
                output, environment,
                recipe="article", filename="extract-article.yaml", title=ARTICLE_TITLE, url=article_url,
                actions=["navigate", "extract-table"],
                artifacts=[result_path.name, "result.png", "result.report.md"],
                report_name="result.report.md",
            )
    commands.run("真实demo命令", [executable, "demo", "--out", outputs / "demo-command"])
    demo = outputs / "demo-command" / "demo"
    receipt = json.loads((demo / "form-submission.json").read_text(encoding="utf-8"))
    require(receipt == {
        "name": "Taylor Example", "email": "taylor@example.test", "project": "Browser pilot",
        "details": "A repeatable two-step form submission.",
    }, f"真实 demo 表单接收内容不正确：{demo / 'form-submission.json'}")
    for suffix in ("csv", "json"):
        verify_rows(demo / f"submission.{suffix}", [{"message": "Request received"}])
    record = verify_run(
        demo, environment,
        recipe="local-form", filename="local-form.yaml", title="Request received", url=None,
        actions=["navigate", "fill", "fill", "click", "wait-for", "fill", "fill", "screenshot", "click", "wait-for", "extract", "screenshot"],
        artifacts=["submission.csv", "submission.json", "form-ready.png", "form-submitted.png", "report.md"],
    )
    final_url = urlsplit(str(record.get("url", "")))
    require(
        final_url.scheme == "http" and final_url.hostname == "127.0.0.1"
        and final_url.port is not None and final_url.path == "/submit",
        f"demo 没有提交到本地临时 HTTP 服务：{record.get('url')}",
    )
    demo_report = (demo / "demo-report.md").read_text(encoding="utf-8")
    for name in ("form-submission.json", "form-ready.png", "form-submitted.png", "report.md"):
        require(name in demo_report, f"demo 报告缺少产物引用：{name}")


def main() -> int:
    if sys.argv[1:] in (["--help"], ["-h"]):
        print(HELP)
        return 0
    if sys.argv[1:]:
        print("错误：不支持额外参数；使用 --help 查看用法。", file=sys.stderr)
        return 2
    temporary_root = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).expanduser().resolve()
    if temporary_root.is_relative_to(ROOT):
        print("错误：TMPDIR 必须位于源码仓库之外，避免污染源码。", file=sys.stderr)
        return 2
    temporary_root.mkdir(parents=True, exist_ok=True)
    workspace = Path(tempfile.mkdtemp(prefix="browser-pilot-installed-", dir=temporary_root))
    print(f"安装包烟测产物（失败时也保留）：{workspace}", flush=True)
    summary: dict[str, object] = {"artifacts": str(workspace), "source": str(ROOT), "status": "running"}
    try:
        browser_cache = browser_cache_path()
        environment = isolated_environment(workspace, browser_cache)
        working_directory = workspace / "中文 工作目录"
        working_directory.mkdir()
        summary.update({"cwd": str(working_directory), "browser_cache": browser_cache})
        write_json(workspace / "summary.json", summary)
        commands = CommandLog(workspace, working_directory, environment)
        installed_environment, executable = install_wheel(workspace, commands)
        exercise_cli(workspace, commands, installed_environment, executable)
        summary.update({"status": "success", "commands": commands.count, "executable": str(executable)})
        print("安装包烟测通过：来源、中文页面、CSV/JSON、报告、运行记录和 PNG 均已核验。", flush=True)
        return 0
    except BaseException as error:
        summary.update({"status": "failed", "error": str(error)})
        (workspace / "failure.log").write_text(traceback.format_exc(), encoding="utf-8")
        print(f"安装包烟测失败：{error}\n完整证据保留在：{workspace}", file=sys.stderr, flush=True)
        return 130 if isinstance(error, KeyboardInterrupt) else 1
    finally:
        write_json(workspace / "summary.json", summary)


if __name__ == "__main__":
    raise SystemExit(main())
