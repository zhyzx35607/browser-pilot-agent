#!/usr/bin/env python3
"""用真实 Chromium 和 browser-pilot CLI 验证 HTML 表格 CSV 导出。"""

from __future__ import annotations

import csv
import hashlib
import os
import shlex
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

PROJECT_ROOT = Path(__file__).resolve().parents[1]
EXPECTED_HEADERS = ["订单号", "商品信息 / 商品", "商品信息 / 备注", "来源页"]
EXPECTED_ROWS = [
    ["ORD-2026-001", "桂花乌龙茶", '礼盒含逗号, 并有 "引号"。'],
    ["ORD-2026-001", "青梅蜜饯", "第一行\n第二行，包装内附手写卡片。"],
]
FIRST_TABLE_MARKER = "仅第一张表数据，不应导出"


class SmokePageHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/tables.html":
            body = """<!doctype html>
              <html lang="zh-CN"><head><meta charset="utf-8">
              <link rel="icon" href="data:,">
              <title>表格 CSV 烟测</title></head><body>
                <table id="inventory">
                  <caption>仓库概览（禁止导出）</caption>
                  <thead><tr><th>仓库</th><th>库存</th></tr></thead>
                  <tbody><tr><td>杭州仓</td><td>仅第一张表数据，不应导出</td></tr></tbody>
                </table>
                <table id="orders">
                  <caption>订单明细（含合并单元格）</caption>
                  <thead>
                    <tr><th rowspan="2">订单号</th><th colspan="2">商品信息</th></tr>
                    <tr><th>商品</th><th>备注</th></tr>
                  </thead>
                  <tbody></tbody>
                </table>
                <script>
                  setTimeout(() => {
                    document.querySelector('#orders tbody').innerHTML = `
                    <tr><td rowspan="2">ORD-2026-001</td><td>桂花乌龙茶</td>
                      <td>礼盒含逗号, 并有 "引号"。</td></tr>
                    <tr><td>青梅蜜饯</td>
                      <td>第一行<br>第二行，包装内附手写卡片。</td></tr>
                    `;
                  }, 350);
                </script>
              </body></html>""".encode("utf-8")
        elif self.path == "/empty.html":
            body = """<!doctype html>
              <html lang="zh-CN"><head><meta charset="utf-8">
              <link rel="icon" href="data:,">
              <title>无表页面</title></head><body><p>此页面没有表格。</p></body></html>""".encode(
                "utf-8"
            )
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


def _wait_for_cdp_port(browser_process: subprocess.Popen[bytes], port_file: Path, log_file: Path) -> str:
    deadline = time.monotonic() + 15
    while not port_file.exists():
        if browser_process.poll() is not None:
            raise RuntimeError("Chromium 启动失败\n" + log_file.read_text(encoding="utf-8"))
        if time.monotonic() >= deadline:
            raise TimeoutError("Chromium CDP 端口启动超时\n" + log_file.read_text(encoding="utf-8"))
        time.sleep(0.1)
    return port_file.read_text(encoding="utf-8").splitlines()[0]


def _run_cli(
    source: str,
    output_path: Path,
    *,
    input_text: str = "",
    table_index: int | None = None,
    launch: bool = False,
) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-m", "browser_pilot.cli", "table-export"]
    if launch:
        command.extend([
            source, "--headless", "--profile", str(output_path.parent / "url-profile"),
        ])
    else:
        command.extend(["--cdp-url", source])
    command.extend(["--out", str(output_path)])
    if table_index is not None:
        command.extend(["--table-index", str(table_index)])

    copyable_command = shlex.join(command)
    if input_text == "2\n\n":
        copyable_command = f"printf '2\\n\\n' | {copyable_command}"
    elif input_text == "\n":
        copyable_command = f"printf '\\n' | {copyable_command}"
    print(f"\n$ {copyable_command}", flush=True)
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
    print(f"退出码：{result.returncode}")
    if result.stdout:
        print("CLI 标准输出：")
        print(result.stdout, end="" if result.stdout.endswith("\n") else "\n")
    if result.stderr:
        print("CLI 标准错误：", file=sys.stderr)
        print(result.stderr, end="" if result.stderr.endswith("\n") else "\n", file=sys.stderr)
    return result


def _check_csv(output_path: Path, page_url: str) -> None:
    if not output_path.is_file() or output_path.stat().st_size == 0:
        raise AssertionError("CLI 未生成非空 CSV 文件")
    with output_path.open(encoding="utf-8", newline="") as csv_file:
        actual = list(csv.reader(csv_file))
    expected = [
        EXPECTED_HEADERS,
        [*EXPECTED_ROWS[0], page_url],
        [*EXPECTED_ROWS[1], page_url],
    ]
    if actual != expected:
        raise AssertionError(f"CSV 单元格内容不匹配：\n实际：{actual!r}\n期望：{expected!r}")
    if FIRST_TABLE_MARKER in output_path.read_text(encoding="utf-8"):
        raise AssertionError("CSV 包含第一张表的数据")

    summary_path = output_path.with_suffix(".summary.md")
    if not summary_path.is_file() or summary_path.stat().st_size == 0:
        raise AssertionError("CLI 未生成非空采集说明")
    summary = summary_path.read_text(encoding="utf-8")
    for expected_text in ("实际采集页数：1", "采集行数：2", page_url):
        if expected_text not in summary:
            raise AssertionError(f"采集说明缺少 {expected_text!r}：\n{summary}")

    print("生成文件证据：")
    for path in (output_path, summary_path):
        content = path.read_bytes()
        print(f"  {path} ({len(content)} bytes, sha256={hashlib.sha256(content).hexdigest()})")
        print(content.decode("utf-8"), end="" if content.endswith(b"\n") else "\n")


def _assert_not_generated(output_path: Path) -> None:
    summary_path = output_path.with_suffix(".summary.md")
    generated = [str(path) for path in (output_path, summary_path) if path.exists()]
    if generated:
        raise AssertionError("失败命令不应生成 CSV 或 summary：" + ", ".join(generated))
    print(f"生成文件证据：CSV 与 summary 均不存在（{output_path}, {summary_path}）")


def _assert_failure(
    result: subprocess.CompletedProcess[str],
    output_path: Path,
    expected_error: str,
) -> None:
    if result.returncode != 2:
        raise AssertionError(f"失败命令应以 2 退出，实际为 {result.returncode}")
    if expected_error not in result.stderr:
        raise AssertionError(f"CLI 错误提示缺少 {expected_error!r}：\n{result.stderr}")
    _assert_not_generated(output_path)


def main() -> int:
    server = ThreadingHTTPServer(("127.0.0.1", 0), SmokePageHandler)
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    browser_process: subprocess.Popen[bytes] | None = None

    try:
        with tempfile.TemporaryDirectory(prefix="browser-pilot-table-csv-") as temp:
            temp_dir = Path(temp)
            profile_path = temp_dir / "chromium-profile"
            port_file = profile_path / "DevToolsActivePort"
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
                port = _wait_for_cdp_port(browser_process, port_file, browser_log_path)
                endpoint = f"http://127.0.0.1:{port}"
                browser = playwright.chromium.connect_over_cdp(endpoint, timeout=10_000)
                page = browser.contexts[0].pages[0]
                browser_errors: list[str] = []
                page.on("pageerror", lambda error: browser_errors.append(str(error)))
                page.on("console", lambda message: (
                    browser_errors.append(f"控制台错误：{message.text}")
                    if message.type == "error" else None
                ))
                page.on("response", lambda response: (
                    browser_errors.append(f"HTTP {response.status}：{response.url}")
                    if response.status >= 500 else None
                ))
                page.goto(page_url, wait_until="domcontentloaded")

                selected_output = temp_dir / "selected-second-table.csv"
                selected = _run_cli(endpoint, selected_output, input_text="2\n\n")
                if selected.returncode != 0:
                    raise AssertionError(f"选择第二张表应成功，退出码为 {selected.returncode}")
                for expected in (
                    "1. 仓库概览（禁止导出）",
                    "2. 订单明细（含合并单元格）",
                    "输入表格序号选择",
                    "表格预览：订单明细（含合并单元格）（#orders）",
                    "表头：订单号 | 商品信息 / 商品 | 商品信息 / 备注",
                    '示例行 1：ORD-2026-001 | 桂花乌龙茶 | 礼盒含逗号, 并有 "引号"。',
                    "示例行 2：ORD-2026-001 | 青梅蜜饯 | 第一行\n第二行，包装内附手写卡片。",
                    "按 Enter 确认导出",
                    page_url,
                ):
                    if expected not in selected.stdout:
                        raise AssertionError(f"CLI 输出缺少 {expected!r}：\n{selected.stdout}")
                _check_csv(selected_output, page_url)

                indexed_output = temp_dir / "indexed-second-table.csv"
                indexed = _run_cli(
                    page_url, indexed_output, input_text="\n", table_index=2, launch=True,
                )
                if indexed.returncode != 0:
                    raise AssertionError(f"按编号导出动态表格应成功，退出码为 {indexed.returncode}")
                if "表格预览：订单明细（含合并单元格）（#orders）" not in indexed.stdout:
                    raise AssertionError("按编号选择第二张表后未显示正确预览")
                _check_csv(indexed_output, page_url)

                page.goto(
                    f"http://127.0.0.1:{server.server_address[1]}/empty.html",
                    wait_until="domcontentloaded",
                )
                no_table_output = temp_dir / "no-table.csv"
                no_table = _run_cli(endpoint, no_table_output)
                _assert_failure(
                    no_table,
                    no_table_output,
                    "browser-pilot 错误：当前 Chromium 页面没有可见的 HTML 表格",
                )

                page.goto(page_url, wait_until="domcontentloaded")
                out_of_range_output = temp_dir / "out-of-range.csv"
                out_of_range = _run_cli(endpoint, out_of_range_output, table_index=3)
                if "可见表格：" not in out_of_range.stdout:
                    raise AssertionError("编号越界前 CLI 未列出当前页面的可见表格")
                _assert_failure(
                    out_of_range,
                    out_of_range_output,
                    "browser-pilot 错误：表格序号无效：请输入上方可见表格列表中的有效编号（1 到 2）",
                )
                if browser_errors:
                    raise AssertionError("浏览器页面异常：\n" + "\n".join(browser_errors))

        print("表格 CSV 烟测通过：交互选表、按编号访问动态表格、逐单元格 CSV 核对、无表与编号越界失败均符合预期；浏览器无页面错误、控制台错误或 HTTP 5xx。")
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
