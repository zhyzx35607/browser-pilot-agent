#!/usr/bin/env python3
"""用真实 Chromium 与 CLI 验证页面表格发现、选择和 CSV 导出。"""

from __future__ import annotations

import csv
import os
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

PROJECT_ROOT = Path(__file__).resolve().parents[1]
EXPECTED_HEADERS = ["订单号", "商品", "备注", "来源页"]
EXPECTED_ROWS = [
    ["ORD-2026-001", "桂花乌龙茶", '礼盒含逗号, 和 "引号"。'],
    ["ORD-2026-002", "青梅蜜饯", "第一行\n第二行，包装内附手写卡片。"],
]


class TablePageHandler(BaseHTTPRequestHandler):
    """提供包含静态表和延迟填充表格的本地页面。"""

    def do_GET(self) -> None:
        if self.path == "/empty.html":
            body = """<!doctype html>
              <html lang="zh-CN">
              <meta charset="utf-8">
              <title>无表页面</title>
              <body><p>此页面没有 HTML 表格。</p></body>
              </html>""".encode("utf-8")
        elif self.path == "/tables.html":
            body = """<!doctype html>
              <html lang="zh-CN">
              <meta charset="utf-8">
              <title>表格发现烟测</title>
              <body>
                <table id="warehouse-table">
                  <caption>仓库概览（固定表）</caption>
                  <thead><tr><th>仓库</th><th>库存</th></tr></thead>
                  <tbody><tr><td>杭州仓</td><td>128</td></tr></tbody>
                </table>
                <table id="dynamic-orders-table">
                  <caption>订单明细（动态表）</caption>
                  <thead><tr><th>订单号</th><th>商品</th><th>备注</th></tr></thead>
                  <tbody></tbody>
                </table>
                <script>
                  window.setTimeout(() => {
                    document.querySelector('#dynamic-orders-table tbody').innerHTML =
                      '<tr><td>ORD-2026-001</td><td>桂花乌龙茶</td>' +
                        '<td>礼盒含逗号, 和 "引号"。</td></tr>' +
                      '<tr><td>ORD-2026-002</td><td>青梅蜜饯</td>' +
                        '<td>第一行<br>第二行，包装内附手写卡片。</td></tr>';
                  }, 350);
                </script>
              </body>
              </html>""".encode("utf-8")
        else:
            self.send_error(404)
            return

        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


def _captured_text(value: str | bytes | None) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value or ""


def _wait_for_cdp_port(
    browser_process: subprocess.Popen[bytes], active_port_path: Path, log_path: Path
) -> str:
    deadline = time.monotonic() + 15
    while not active_port_path.exists():
        if browser_process.poll() is not None:
            raise RuntimeError(
                "Chromium 启动失败\n" + log_path.read_text(encoding="utf-8")
            )
        if time.monotonic() >= deadline:
            raise TimeoutError(
                "Chromium CDP 端口启动超时\n" + log_path.read_text(encoding="utf-8")
            )
        time.sleep(0.1)
    return active_port_path.read_text(encoding="utf-8").splitlines()[0]


def _read_csv(output_path: Path) -> tuple[list[str], list[dict[str, str]]]:
    if not output_path.is_file() or output_path.stat().st_size == 0:
        raise AssertionError("CLI 未生成非空 CSV 文件")
    with output_path.open(encoding="utf-8", newline="") as csv_file:
        reader = csv.DictReader(csv_file)
        if reader.fieldnames is None:
            raise AssertionError("CSV 缺少表头")
        return reader.fieldnames, list(reader)


def _run_cli(
    endpoint: str,
    output_path: Path,
    *,
    selector: str | None = None,
    table_index: int | None = None,
    expect_failure: bool = False,
) -> subprocess.CompletedProcess[str]:
    command = [
        sys.executable,
        "-m",
        "browser_pilot.cli",
        "table-export",
        "--cdp-url",
        endpoint,
        "--out",
        str(output_path),
    ]
    input_text = "\n"
    if selector is not None:
        command.extend(["--table-selector", selector])
    if table_index is not None:
        command.extend(["--table-index", str(table_index)])
    try:
        result = subprocess.run(
            command,
            cwd=PROJECT_ROOT,
            env=os.environ.copy(),
            input=input_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
            timeout=60,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            "表格导出 CLI 超时\n"
            f"标准输出：\n{_captured_text(exc.stdout)}\n"
            f"标准错误：\n{_captured_text(exc.stderr)}"
        ) from exc
    if result.returncode and not expect_failure:
        raise RuntimeError(
            f"表格导出 CLI 退出码为 {result.returncode}\n"
            f"标准输出：\n{result.stdout}\n标准错误：\n{result.stderr}"
        )
    if not result.returncode and expect_failure:
        raise AssertionError("无表页面上的表格导出 CLI 应失败，但实际返回 0")
    return result


def _check_cli_output(
    result: subprocess.CompletedProcess[str],
    page_url: str,
    *,
    discovered: bool = True,
) -> None:
    expected_output = (
        ("可见表格：", "1. 仓库概览（固定表）", "2. 订单明细（动态表）")
        if discovered
        else ()
    ) + (
        "表格预览：订单明细（动态表）（#dynamic-orders-table）",
        "表头：订单号 | 商品 | 备注",
        '示例行 1：ORD-2026-001 | 桂花乌龙茶 | 礼盒含逗号, 和 "引号"。',
        "示例行 2：ORD-2026-002 | 青梅蜜饯 | 第一行\n第二行，包装内附手写卡片。",
        "按 Enter 确认导出",
        page_url,
    )
    for expected in expected_output:
        if expected not in result.stdout:
            raise AssertionError(f"CLI 输出缺少 {expected!r}\n{result.stdout}")
    if not result.stdout.index("表格预览：") < result.stdout.index("按 Enter 确认导出"):
        raise AssertionError("CLI 应先显示所选动态表的预览，再提示确认导出")


def _check_csv(output_path: Path, page_url: str) -> None:
    headers, rows = _read_csv(output_path)
    if headers != EXPECTED_HEADERS:
        raise AssertionError(f"CSV 表头不正确：{headers!r}")
    actual_rows = [[row[column] for column in EXPECTED_HEADERS[:-1]] for row in rows]
    if actual_rows != EXPECTED_ROWS:
        raise AssertionError(f"CSV 数据不正确：{actual_rows!r}")
    if any(row["来源页"] != page_url for row in rows):
        raise AssertionError(f"CSV 来源页应均为 {page_url!r}")
    if any("杭州仓" in value for row in rows for value in row.values()):
        raise AssertionError("CSV 包含未选择的仓库概览表")

    raw_csv = output_path.read_text(encoding="utf-8")
    for expected in ('"礼盒含逗号, 和 ""引号""。"', '"第一行\n第二行，包装内附手写卡片。"'):
        if expected not in raw_csv:
            raise AssertionError(f"CSV 特殊字符未正确转义：{expected!r}")

    summary_path = output_path.with_suffix(".summary.md")
    if not summary_path.is_file():
        raise AssertionError("CLI 未生成 CSV 采集说明")
    summary = summary_path.read_text(encoding="utf-8")
    for expected in ("实际采集页数：1", "采集行数：2", page_url):
        if expected not in summary:
            raise AssertionError(f"采集说明缺少 {expected!r}：\n{summary}")


def main() -> int:
    server = ThreadingHTTPServer(("127.0.0.1", 0), TablePageHandler)
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()

    browser_process: subprocess.Popen[bytes] | None = None
    try:
        with tempfile.TemporaryDirectory(prefix="browser-pilot-page-table-csv-") as temp:
            temp_dir = Path(temp)
            profile_path = temp_dir / "chromium-profile"
            active_port_path = profile_path / "DevToolsActivePort"
            output_path = temp_dir / "selected-dynamic-table.csv"
            browser_log_path = temp_dir / "chromium.log"
            page_url = f"http://127.0.0.1:{server.server_address[1]}/tables.html"

            with (
                sync_playwright() as playwright,
                browser_log_path.open("w", encoding="utf-8") as browser_log,
            ):
                browser_environment = os.environ.copy()
                browser_environment["TMPDIR"] = "."
                browser_process = subprocess.Popen(
                    [
                        playwright.chromium.executable_path,
                        "--headless=new",
                        "--no-sandbox",
                        "--disable-dev-shm-usage",
                        "--no-first-run",
                        "--remote-debugging-port=0",
                        "--remote-debugging-address=127.0.0.1",
                        f"--user-data-dir={profile_path}",
                        "about:blank",
                    ],
                    cwd=temp_dir,
                    env=browser_environment,
                    stdout=browser_log,
                    stderr=browser_log,
                )
                port = _wait_for_cdp_port(browser_process, active_port_path, browser_log_path)
                endpoint = f"http://127.0.0.1:{port}"
                browser = playwright.chromium.connect_over_cdp(endpoint, timeout=10_000)
                page = browser.contexts[0].pages[0]
                page.goto(page_url, wait_until="domcontentloaded")

                result = _run_cli(endpoint, output_path, table_index=2)
                _check_cli_output(result, page_url)
                _check_csv(output_path, page_url)
                selector_output = temp_dir / "selected-by-selector.csv"
                selector_result = _run_cli(
                    endpoint,
                    selector_output,
                    selector="#dynamic-orders-table",
                )
                _check_cli_output(selector_result, page_url, discovered=False)
                _check_csv(selector_output, page_url)
                empty_url = f"http://127.0.0.1:{server.server_address[1]}/empty.html"
                page.goto(empty_url, wait_until="domcontentloaded")
                no_table_output = temp_dir / "no-table.csv"
                no_table_result = _run_cli(
                    endpoint,
                    no_table_output,
                    expect_failure=True,
                )
                if no_table_result.returncode != 2:
                    raise AssertionError(
                        f"无表页面应以退出码 2 失败，实际为 {no_table_result.returncode}"
                    )
                no_table_message = "browser-pilot 错误：当前 Chromium 页面没有可见的 HTML 表格"
                if no_table_message not in no_table_result.stderr:
                    raise AssertionError(
                        f"无表错误提示不正确：\n{no_table_result.stderr}"
                    )
                no_table_summary = no_table_output.with_suffix(".summary.md")
                if no_table_output.exists() or no_table_summary.exists():
                    raise AssertionError("无表页面不应创建 CSV 或采集说明文件")
                print(result.stdout, end="")
                print(selector_result.stdout, end="")
                print(no_table_result.stderr, end="")
                print(
                    "表格选择与 CSV 导出烟测通过：已验证两张表发现、编号选择、动态表导出、"
                    "独立 CSV 读取，以及无表提示和不落盘。"
                )
                return 0
    finally:
        if browser_process is not None and browser_process.poll() is None:
            browser_process.terminate()
            try:
                browser_process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                browser_process.kill()
                browser_process.wait(timeout=5)
        server.shutdown()
        server.server_close()
        server_thread.join(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
