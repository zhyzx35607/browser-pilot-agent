#!/usr/bin/env python3
"""用真实 Chromium 和正式 CLI 验证动态表格当前页的 CSV 导出。"""

from __future__ import annotations

import csv
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

PROJECT_ROOT = Path(__file__).resolve().parents[1]
EXPECTED_HEADERS = ["商品", "分类", "说明", "编号"]
EXPECTED_ROWS = [
    ["青瓷茶杯", "厨房用品, 茶具", '釉面细腻，"适合日常"\n使用。', "CN-001"],
    ["手工织巾", "家纺", '清洗前请先 "单独" 浸泡。', "CN-002"],
]
STOP_AT_CURRENT_PAGE = "未配置下一页选择器，仅采集当前页"
EXPECTED_TABLE_LIST = (
    "可见表格：\n"
    "  1. 商品清单概览；3 行、2 列；表头：项目 | 当前值\n"
    "  2. 商品清单（第 1 页）；2 行、4 列；表头：商品 | 分类 | 说明 | 编号"
)


def wait_for_server(server: subprocess.Popen[bytes], log_path: Path) -> str:
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        log = log_path.read_text(encoding="utf-8")
        if server.poll() is not None:
            raise RuntimeError(f"示例站启动失败：\n{log}")
        match = re.search(r"http://127\.0\.0\.1:(\d+)/dynamic\.html", log)
        if match:
            return match.group(0)
        time.sleep(0.05)
    raise TimeoutError(f"示例站启动超时：\n{log_path.read_text(encoding='utf-8')}")


def capture_current_page(page_url: str, artifacts: Path) -> None:
    errors: list[str] = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 900})
            page.on("pageerror", lambda error: errors.append(f"pageerror：{error}"))
            page.on(
                "console",
                lambda message: errors.append(f"console.error：{message.text}")
                if message.type == "error" else None,
            )
            page.on(
                "response",
                lambda response: errors.append(f"HTTP {response.status}：{response.url}")
                if response.status >= 500 else None,
            )
            page.goto(page_url, wait_until="domcontentloaded")
            page.get_by_text("第 1 页 / 共 4 页", exact=True).wait_for()
            page.locator("#dynamic-orders").wait_for(state="visible")
            rows = page.locator("#dynamic-orders tbody tr").evaluate_all(
                "rows => rows.map(row => [...row.cells].map(cell => cell.innerText))"
            )
            if rows != EXPECTED_ROWS:
                raise AssertionError(f"动态表格当前页数据不匹配：{rows!r}")
            screenshot = artifacts / "screenshots" / "dynamic-page-1.png"
            page.screenshot(path=str(screenshot), full_page=True)
            if not screenshot.is_file() or screenshot.stat().st_size == 0:
                raise AssertionError("未生成非空的动态数据截图")
        finally:
            browser.close()
    (artifacts / "browser-check.txt").write_text(
        "\n".join(errors) + "\n" if errors else
        f"pageerror、console.error 和 HTTP 5xx 均为 0。\n页面：{page_url}\n",
        encoding="utf-8",
    )
    if errors:
        raise AssertionError("浏览器检测到异常：\n" + "\n".join(errors))


def export_table(
    page_url: str,
    artifacts: Path,
    *,
    table_index: int,
    headers: list[str],
    rows: list[list[str]],
    interactive: bool = False,
) -> None:
    name = f"table-{table_index}"
    csv_path = artifacts / "csv" / f"{name}.csv"
    command = [
        sys.executable, "-m", "browser_pilot.cli", "table-export", page_url,
        "--out", str(csv_path),
        "--profile", str(artifacts / "profiles" / name), "--headless",
    ]
    if not interactive:
        command.extend(("--table-index", str(table_index)))
    cli_input = f"{table_index}\n\n" if interactive else "\n"
    (artifacts / "commands" / f"{name}.txt").write_text(
        f"cwd: {PROJECT_ROOT}\ncommand: {shlex.join(command)}\nstdin: {cli_input!r}\n",
        encoding="utf-8",
    )
    stdout_path = artifacts / "stdout" / f"{name}.txt"
    stderr_path = artifacts / "stderr" / f"{name}.txt"
    with (
        stdout_path.open("w", encoding="utf-8") as stdout_log,
        stderr_path.open("w", encoding="utf-8") as stderr_log,
    ):
        result = subprocess.run(
            command, cwd=PROJECT_ROOT, input=cli_input, text=True, encoding="utf-8",
            stdout=stdout_log, stderr=stderr_log, timeout=90, check=False,
        )
    stdout = stdout_path.read_text(encoding="utf-8")
    if result.returncode != 0:
        raise RuntimeError(
            f"正式 CLI 退出码为 {result.returncode}\n标准输出：\n{stdout}\n"
            f"标准错误：\n{stderr_path.read_text(encoding='utf-8')}"
        )
    for expected in (EXPECTED_TABLE_LIST, STOP_AT_CURRENT_PAGE):
        if expected not in stdout:
            raise AssertionError(f"CLI 输出缺少 {expected!r}：\n{stdout}")
    if not csv_path.is_file() or csv_path.stat().st_size == 0:
        raise AssertionError("正式 CLI 未生成非空 CSV")
    with csv_path.open(encoding="utf-8", newline="") as csv_file:
        records = list(csv.reader(csv_file))
    expected_records = [[*headers, "来源页"], *[[*row, page_url] for row in rows]]
    if records != expected_records:
        raise AssertionError(
            f"CSV 单元格不匹配\n实际：{records!r}\n期望：{expected_records!r}"
        )
    summary_path = csv_path.with_suffix(".summary.md")
    if not summary_path.is_file() or summary_path.stat().st_size == 0:
        raise AssertionError("正式 CLI 未生成非空采集摘要")
    summary = summary_path.read_text(encoding="utf-8")
    for expected in (
        "实际采集页数：1", f"采集行数：{len(rows)}", STOP_AT_CURRENT_PAGE, page_url,
    ):
        if expected not in summary:
            raise AssertionError(f"采集摘要缺少 {expected!r}：\n{summary}")


def main() -> int:
    artifacts = Path(tempfile.mkdtemp(prefix="browser-pilot-dynamic-table-csv-"))
    for directory in ("commands", "stdout", "stderr", "csv", "screenshots", "profiles"):
        (artifacts / directory).mkdir()
    server: subprocess.Popen[bytes] | None = None
    try:
        server_command = [
            sys.executable, "-u", str(PROJECT_ROOT / "examples/table_export/server.py"),
            "--host", "127.0.0.1", "--port", "0",
        ]
        (artifacts / "commands" / "server.txt").write_text(
            f"cwd: {PROJECT_ROOT}\ncommand: {shlex.join(server_command)}\n",
            encoding="utf-8",
        )
        server_log = artifacts / "server.log"
        with server_log.open("wb") as log:
            server = subprocess.Popen(
                server_command, cwd=PROJECT_ROOT, stdout=log, stderr=subprocess.STDOUT,
            )
        page_url = wait_for_server(server, server_log)
        capture_current_page(page_url, artifacts)
        export_table(
            page_url, artifacts, table_index=1, interactive=True,
            headers=["项目", "当前值"],
            rows=[
                ["数据接口", "/api/orders"],
                ["页数", "4 页"],
                ["导出表格", "#dynamic-orders"],
            ],
        )
        export_table(
            page_url, artifacts, table_index=2,
            headers=EXPECTED_HEADERS, rows=EXPECTED_ROWS,
        )
        print("动态表格 CSV 烟测通过：CLI 列出两张表并分别按编号导出，两份 CSV 逐格校验通过。")
        print("当前页动态数据截图已保存，console.error、pageerror 和 HTTP 5xx 均为 0。")
        print(f"产物目录：{artifacts}")
        return 0
    except Exception as exc:
        (artifacts / "FAILURE.txt").write_text(
            f"{type(exc).__name__}: {exc}\n", encoding="utf-8"
        )
        print(f"烟测失败，诊断产物已保留：{artifacts}\n{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        if server is not None and server.poll() is None:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)
        shutil.rmtree(artifacts / "profiles", ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
