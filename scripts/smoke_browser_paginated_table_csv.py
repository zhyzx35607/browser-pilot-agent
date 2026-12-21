#!/usr/bin/env python3
"""用本地动态页面和正式 CLI 烟测分页表格 CSV 导出。"""

from __future__ import annotations

import csv
import json
import shutil
import shlex
import socket
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

from playwright.sync_api import sync_playwright

PROJECT_ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_SERVER = PROJECT_ROOT / "examples" / "paginated_table" / "server.py"
DEFAULT_PORT = 8765
STOP_AT_LIMIT_2 = "已达到最大页数限制（2 页），仍可能有后续页面"
STOP_AT_LAST_PAGE = "下一页按钮不可用，已到末页"
STOP_CURRENT_PAGE = "未配置下一页选择器，仅采集当前页"


def select_server_port() -> int:
    with socket.socket() as probe:
        try:
            probe.bind(("127.0.0.1", DEFAULT_PORT))
            return DEFAULT_PORT
        except OSError:
            probe.bind(("127.0.0.1", 0))
            return int(probe.getsockname()[1])


def wait_for_server(server: subprocess.Popen[str], base_url: str) -> None:
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if server.poll() is not None:
            output, _ = server.communicate()
            raise RuntimeError(f"示例服务器启动失败：\n{output}")
        try:
            with urlopen(base_url, timeout=1) as response:
                page = response.read().decode("utf-8")
            if '<title>动态分页商品表</title>' in page:
                return
        except (OSError, URLError):
            time.sleep(0.2)
    raise RuntimeError(f"示例服务器未能在 {base_url} 就绪")


def load_expected_data(base_url: str) -> tuple[list[str], list[list[list[str]]]]:
    pages: list[list[list[str]]] = []
    headers: list[str] | None = None
    page_count: int | None = None
    for page_number in range(1, 10):
        endpoint = f"{base_url.rstrip('/')}/api/orders?page={page_number}"
        with urlopen(endpoint, timeout=5) as response:
            payload = json.load(response)
        if page_count is None:
            page_count = payload["page_count"]
        if payload["page"] != page_number or payload["page_count"] != page_count:
            raise AssertionError(f"示例 API 返回了不一致的分页信息：{payload!r}")
        rows = payload["rows"]
        if not rows:
            raise AssertionError(f"示例 API 第 {page_number} 页没有数据")
        if headers is None:
            headers = list(rows[0])
        if any(list(row) != headers for row in rows):
            raise AssertionError("示例 API 各行字段不一致")
        pages.append([[row[header] for header in headers] for row in rows])
        if page_number == page_count:
            break
    if headers is None or page_count is None or len(pages) != page_count:
        raise AssertionError("未能从示例 API 读取完整分页数据")
    if page_count != 3 or any(len(rows) != 2 for rows in pages):
        raise AssertionError("示例应提供三页、每页两行数据")
    all_rows = [row for page_rows in pages for row in page_rows]
    if not any("," in value for row in all_rows for value in row):
        raise AssertionError("示例数据应包含逗号，以覆盖 CSV 转义")
    if not any("\n" in value for row in all_rows for value in row):
        raise AssertionError("示例数据应包含单元格内换行，以覆盖 CSV 转义")
    if not any(row in pages[1] for row in pages[0]):
        raise AssertionError("示例数据应包含跨页重复行")
    return headers, pages


def create_artifacts() -> Path:
    artifact_root = Path(
        tempfile.mkdtemp(
            prefix="browser-pilot-browser-paginated-table-csv-",
            dir=tempfile.gettempdir(),
        )
    )
    for directory in ("commands", "stdout", "stderr", "csv", "profiles"):
        (artifact_root / directory).mkdir()
    (artifact_root / "README.txt").write_text(
        "本目录由 scripts/smoke_browser_paginated_table_csv.py 生成。\n"
        "commands/、stdout/ 与 stderr/ 保存正式 CLI 的调用记录和输出；\n"
        "csv/ 保存 CLI 原样生成的 CSV 与摘要；profiles/ 在命令结束后清理。\n",
        encoding="utf-8",
    )
    return artifact_root


def run_export(
    artifact_root: Path,
    base_url: str,
    name: str,
    *,
    max_pages: int | None,
    paginate: bool,
    expected_returncode: int = 0,
) -> subprocess.CompletedProcess[str]:
    output_path = artifact_root / "csv" / f"{name}.csv"
    profile_path = artifact_root / "profiles" / name
    profile_path.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable,
        "-m",
        "browser_pilot.cli",
        "table-export",
        base_url,
        "--table-selector",
        "#orders",
    ]
    if paginate:
        command.extend(["--next-selector", "#next-page"])
    if max_pages is not None:
        command.extend(["--max-pages", str(max_pages)])
    command.extend(
        ["--out", str(output_path), "--profile", str(profile_path), "--headless"]
    )
    (artifact_root / "commands" / f"{name}.txt").write_text(
        f"cwd: <PROJECT_ROOT>\ncommand: {shlex.join(command)}\nstdin: '\\n'（确认导出）\n",
        encoding="utf-8",
    )

    try:
        result = subprocess.run(
            command,
            cwd=PROJECT_ROOT,
            input="\n",
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
            timeout=90,
        )
    except subprocess.TimeoutExpired as exc:
        stdout = _captured_text(exc.stdout)
        stderr = _captured_text(exc.stderr)
        (artifact_root / "stdout" / f"{name}.txt").write_text(stdout, encoding="utf-8")
        (artifact_root / "stderr" / f"{name}.txt").write_text(stderr, encoding="utf-8")
        raise RuntimeError(
            f"正式 CLI 超时：{name}\n标准输出：\n{stdout}\n标准错误：\n{stderr}"
        ) from exc
    finally:
        shutil.rmtree(profile_path, ignore_errors=True)

    (artifact_root / "stdout" / f"{name}.txt").write_text(
        result.stdout, encoding="utf-8"
    )
    (artifact_root / "stderr" / f"{name}.txt").write_text(
        result.stderr, encoding="utf-8"
    )
    if result.returncode != expected_returncode:
        raise AssertionError(
            f"{name} 正式 CLI 退出码应为 {expected_returncode}，"
            f"实际为 {result.returncode}\n"
            f"标准输出：\n{result.stdout}\n标准错误：\n{result.stderr}"
        )
    return result


def read_csv(path: Path) -> list[list[str]]:
    if not path.is_file() or path.stat().st_size == 0:
        raise AssertionError(f"正式 CLI 未生成非空 CSV：{path}")
    with path.open(encoding="utf-8", newline="") as csv_file:
        return list(csv.reader(csv_file))


def check_summary(
    output_path: Path, *, pages: int, rows: int, stop_reason: str
) -> str:
    summary_path = output_path.with_suffix(".summary.md")
    if not summary_path.is_file():
        raise AssertionError(f"正式 CLI 未生成采集摘要：{summary_path}")
    summary = summary_path.read_text(encoding="utf-8")
    for expected in (
        f"实际采集页数：{pages}",
        f"采集行数：{rows}",
        f"停止原因：{stop_reason}",
    ):
        if expected not in summary:
            raise AssertionError(f"采集摘要缺少 {expected!r}：\n{summary}")
    return summary


def check_live_browser(
    artifact_root: Path,
    base_url: str,
    headers: list[str],
    pages: list[list[list[str]]],
) -> None:
    checked_pages: list[str] = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 900})
            page.goto(base_url, wait_until="domcontentloaded")
            page.locator("#orders thead th").first.wait_for()
            actual_headers = page.locator("#orders thead th").all_text_contents()
            if actual_headers != headers:
                raise AssertionError(f"真实浏览器表头不匹配：{actual_headers!r}")
            for page_index, expected_rows in enumerate(pages):
                expected_status = f"第 {page_index + 1} 页 / 共 {len(pages)} 页"
                page.wait_for_function(
                    "expected => document.querySelector('#page-label').textContent === expected",
                    arg=expected_status,
                )
                actual_rows = page.locator("#orders tbody tr").evaluate_all(
                    "rows => rows.map(row => [...row.cells].map(cell => cell.textContent))"
                )
                if actual_rows != expected_rows:
                    raise AssertionError(
                        f"真实浏览器第 {page_index + 1} 页数据不匹配：{actual_rows!r}"
                    )
                next_button = page.locator("#next-page")
                if page_index == len(pages) - 1:
                    if not next_button.is_disabled():
                        raise AssertionError("真实浏览器中的末页下一页按钮应为禁用状态")
                    if next_button.inner_text() != "已是最后一页":
                        raise AssertionError("真实浏览器未显示末页按钮文案")
                else:
                    if next_button.is_disabled():
                        raise AssertionError("真实浏览器中的中间页下一页按钮不应禁用")
                    next_button.click()
                checked_pages.append(expected_status)
        finally:
            browser.close()
    (artifact_root / "browser-check.txt").write_text(
        "真实 Chromium 已实际检查并点击：\n"
        + "\n".join(f"- {page_status}" for page_status in checked_pages)
        + "\n第三页下一页按钮已禁用。\n",
        encoding="utf-8",
    )


def check_full_export(
    artifact_root: Path,
    base_url: str,
    headers: list[str],
    pages: list[list[list[str]]],
) -> None:
    name = "complete-three-pages"
    output_path = artifact_root / "csv" / f"{name}.csv"
    result = run_export(
        artifact_root, base_url, name, max_pages=10, paginate=True
    )
    source_url = base_url
    expected_data = [row for page_rows in pages for row in page_rows]
    expected_records = [
        [*headers, "来源页"],
        *[[*row, source_url] for row in expected_data],
    ]
    records = read_csv(output_path)
    if records != expected_records:
        raise AssertionError(
            f"三页 CSV 逐格内容不匹配：\n实际：{records!r}\n期望：{expected_records!r}"
        )
    duplicated_rows = [row for row in pages[0] if row in pages[1]]
    if not duplicated_rows or any(
        records.count([*row, source_url]) != 2 for row in duplicated_rows
    ):
        raise AssertionError("完全相同的跨页数据行必须在 CSV 中各保留一次")
    check_summary(
        output_path, pages=3, rows=len(expected_data), stop_reason=STOP_AT_LAST_PAGE
    )
    if STOP_AT_LAST_PAGE not in result.stdout:
        raise AssertionError("CLI 未识别第三页已禁用的下一页按钮")


def check_two_page_limit(
    artifact_root: Path,
    base_url: str,
    headers: list[str],
    pages: list[list[list[str]]],
) -> None:
    name = "two-page-limit"
    output_path = artifact_root / "csv" / f"{name}.csv"
    result = run_export(
        artifact_root,
        base_url,
        name,
        max_pages=2,
        paginate=True,
        expected_returncode=0,
    )
    source_url = base_url
    expected_data = [*pages[0], *pages[1]]
    expected_records = [
        [*headers, "来源页"],
        *[[*row, source_url] for row in expected_data],
    ]
    records = read_csv(output_path)
    if records != expected_records:
        raise AssertionError(
            f"两页上限 CSV 不匹配或误采第三页：\n{records!r}"
        )
    check_summary(
        output_path, pages=2, rows=len(expected_data), stop_reason=STOP_AT_LIMIT_2
    )
    if STOP_AT_LIMIT_2 not in result.stdout:
        raise AssertionError("CLI 未报告已达到两页上限")


def check_legacy_single_page(
    artifact_root: Path,
    base_url: str,
    headers: list[str],
    pages: list[list[list[str]]],
) -> None:
    name = "legacy-single-page"
    output_path = artifact_root / "csv" / f"{name}.csv"
    run_export(artifact_root, base_url, name, max_pages=None, paginate=False)
    source_url = base_url
    expected_records = [
        [*headers, "来源页"],
        *[[*row, source_url] for row in pages[0]],
    ]
    records = read_csv(output_path)
    if records != expected_records:
        raise AssertionError(f"旧式单页 CSV 内容不正确：\n{records!r}")
    check_summary(
        output_path, pages=1, rows=len(pages[0]), stop_reason=STOP_CURRENT_PAGE
    )


def _captured_text(value: str | bytes | None) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value or ""


def main() -> int:
    artifact_root = create_artifacts()
    port = select_server_port()
    base_url = f"http://127.0.0.1:{port}/"
    server = subprocess.Popen(
        [
            sys.executable,
            str(EXAMPLE_SERVER),
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=PROJECT_ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
    )
    try:
        wait_for_server(server, base_url)
        headers, pages = load_expected_data(base_url)
        check_live_browser(artifact_root, base_url, headers, pages)
        check_full_export(artifact_root, base_url, headers, pages)
        check_two_page_limit(artifact_root, base_url, headers, pages)
        check_legacy_single_page(artifact_root, base_url, headers, pages)
        print(
            "分页表格 CSV 浏览器烟测通过：真实示例三页合并、中文及 CSV 特殊字符、"
            "跨页重复行保留、两页上限、末页禁用按钮和旧式单页均通过。"
        )
        print(f"审查产物目录：{artifact_root}")
        return 0
    except Exception:
        failure_text = traceback.format_exc()
        (artifact_root / "FAILURE.txt").write_text(failure_text, encoding="utf-8")
        print(f"烟测失败；诊断产物保留在：{artifact_root}", file=sys.stderr)
        print(failure_text, file=sys.stderr)
        return 1
    finally:
        if server.poll() is None:
            server.terminate()
        try:
            server_output, _ = server.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
            server_output, _ = server.communicate()
        (artifact_root / "server.log").write_text(
            server_output or "", encoding="utf-8"
        )
        shutil.rmtree(artifact_root / "profiles", ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
