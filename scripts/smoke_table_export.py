"""用真实 Chromium 验证表格选择、CDP 当前页和 CSV 导出。"""

from __future__ import annotations

import csv
import argparse
import functools
import http.server
import os
import shlex
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Sequence
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

PROJECT_ROOT = Path(__file__).resolve().parents[1]
FIXTURE_ROOT = PROJECT_ROOT / "examples" / "table_export"
EXPECTED_HEADERS = ["商品", "分类", "说明", "编号"]
EXPECTED_ROWS = [
    ["青瓷茶杯", "厨房用品", "釉面细腻，适合日常使用。", "CN-001"],
    ["手工织巾", "家纺", '清洗前请先 "单独" 浸泡。', "CN-002"],
    ["春日花瓶", "家居", "瓶口较窄，适合放置\n单枝花。", "CN-003"],
    ["限定礼盒", "礼品, 节庆", '包装上印有 "春日限定" 字样。', "CN-004"],
    ["蓝釉餐盘", "厨房用品", "蓝白渐变，适合摆放甜点。", "CN-005"],
    ["旅行茶具", "户外", '收纳后仅 12 厘米，附赠 "便携袋"。', "CN-006"],
    ["手写卡片", "", "留空分类，供导出时检查空单元格。", "CN-007"],
]
STOP_AT_LIMIT = "已达到最大页数限制（1 页）"
STOP_AT_LAST_PAGE = "下一页按钮不可用，已到末页"
STOP_DUPLICATE = "下一页内容与已采集页面相同，已停止以避免重复采集"
STOP_SINGLE_PAGE = "未配置下一页选择器，仅采集当前页，未验证后续页"
SUBMITTED_REQUESTS: list[str] = []


class QuietRequestHandler(http.server.SimpleHTTPRequestHandler):
    """提供三页示例及网址变化的重复页夹具。"""

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if path == "/submit.html":
            payload = """<!doctype html>
              <meta charset="utf-8">
              <table id="orders">
                <thead><tr><th>商品</th></tr></thead>
                <tbody><tr><td>待处理订单</td></tr></tbody>
              </table>
              <form action="/submitted" method="get">
                <button id="next-page" type="submit">下一页</button>
              </form>""".encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if path == "/submitted":
            SUBMITTED_REQUESTS.append(self.path)
            payload = b"<html><body>submitted</body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if path in {"/repeat.html", "/async.html"}:
            page = (FIXTURE_ROOT / "page-1.html").read_text(encoding="utf-8")
            page = page.replace(
                '<button id="next-page" type="button" '
                'onclick="window.location.href=\'page-2.html\'">下一页</button>',
                '<button id="next-page" type="button">下一页</button>',
            )
            if path == "/async.html":
                page = page.replace(
                    "</body>",
                    """<script>
                      const body = document.querySelector('#orders tbody');
                      const nextRows = '<tr><td>测试货品丙</td><td>测试</td>' +
                        '<td>延迟加载后的完整记录。</td><td>SIM-003</td></tr>';
                      document.querySelector('#next-page').addEventListener('click', () => {
                        body.innerHTML = '<tr><td colspan="4">正在加载</td></tr>';
                        setTimeout(() => { body.innerHTML = nextRows; }, 700);
                      });
                    </script></body>""",
                )
                payload = page.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return
            page = page.replace(
                "</body>",
                """<script>
                  const body = document.querySelector('#orders tbody');
                  const firstPageRows = body.innerHTML;
                  const secondPageRows = '<tr><td>测试货品甲</td><td>测试</td>' +
                    '<td>模拟的第二页内容。</td><td>SIM-001</td></tr>' +
                    '<tr><td>测试货品乙</td><td>测试</td>' +
                    '<td>用于验证重复页。</td><td>SIM-002</td></tr>';
                  let showingSecondPage = false;
                  document.querySelector('#next-page').addEventListener('click', () => {
                    body.innerHTML = showingSecondPage ? firstPageRows : secondPageRows;
                    showingSecondPage = !showingSecondPage;
                    history.pushState({}, '', showingSecondPage
                      ? '/repeat.html?page=2' : '/repeat.html?page=1');
                  });
                </script></body>""",
            )
            payload = page.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        super().do_GET()

    def log_message(self, format: str, *args: object) -> None:
        pass


def run_export(
    *,
    url: str,
    output_path: Path,
    profile_path: Path,
    max_pages: int | None = 1,
    next_selector: str | None = "#next-page",
    expected_exit_code: int = 0,
    timeout_seconds: int = 60,
) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    # uv otherwise creates/uses .venv in the checkout; keep test environments
    # in the factory's temporary directory as required by this workspace.
    environment.setdefault(
        "UV_PROJECT_ENVIRONMENT", str(Path(tempfile.gettempdir()) / "venv")
    )
    try:
        command = [
            "uv",
            "run",
            "--offline",
            "--no-sync",
            "--project",
            str(PROJECT_ROOT),
            "browser-pilot",
            "table-export",
            url,
            "--table-selector",
            "#orders",
        ]
        if next_selector is not None:
            command.extend(("--next-selector", next_selector))
        if max_pages is not None:
            command.extend(("--max-pages", str(max_pages)))
        command.extend(
            (
                "--out",
                str(output_path),
                "--profile",
                str(profile_path),
                "--headless",
            )
        )
        result = subprocess.run(
            command,
            cwd=PROJECT_ROOT,
            check=False,
            input="\n",
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=environment,
            timeout=timeout_seconds,
        )
    except subprocess.TimeoutExpired as exc:
        def captured(value: str | bytes | None) -> str:
            if isinstance(value, bytes):
                return value.decode("utf-8", errors="replace")
            return value or ""

        raise RuntimeError(
            f"表格导出命令超时（{timeout_seconds} 秒）：{url}\n"
            f"标准输出：\n{captured(exc.stdout)}\n"
            f"标准错误：\n{captured(exc.stderr)}"
        ) from exc
    if result.returncode != expected_exit_code:
        raise RuntimeError(
            f"表格导出命令退出码应为 {expected_exit_code}，"
            f"实际为 {result.returncode}\n"
            f"标准输出：\n{result.stdout}\n标准错误：\n{result.stderr}"
        )
    return result


def check_result_status(
    result: subprocess.CompletedProcess[str],
    *,
    status_label: str,
    pages: int,
    rows: int,
    output_path: Path,
    stop_reason: str,
) -> None:
    expected = (
        f"{status_label}：共 {pages} 页、{rows} 行。",
        f"CSV 文件：{output_path.resolve()}",
        stop_reason,
    )
    for value in expected:
        if value not in result.stdout:
            raise AssertionError(f"终端未报告 {value!r}：\n{result.stdout}")


def save_cli_evidence(
    directory: Path,
    name: str,
    result: subprocess.CompletedProcess[str],
    *,
    base_url: str,
    private_path: Path,
) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    redaction = "http://127.0.0.1:<本地临时端口>"
    private_marker = "<临时 Chromium 配置>"
    command = shlex.join(result.args).replace(base_url, redaction).replace(
        str(private_path), private_marker
    )
    (directory / f"{name}.command.txt").write_text(command + "\n", encoding="utf-8")
    for suffix, value in (("stdout", result.stdout), ("stderr", result.stderr)):
        (directory / f"{name}.{suffix}.txt").write_text(
            value.replace(base_url, redaction).replace(str(private_path), private_marker),
            encoding="utf-8",
        )
    (directory / f"{name}.exit-code.txt").write_text(
        f"{result.returncode}\n", encoding="utf-8"
    )


def redact_artifact_urls(directory: Path, base_url: str) -> None:
    redaction = "http://127.0.0.1:<本地临时端口>"
    for path in directory.iterdir():
        if path.is_file() and path.suffix in {".csv", ".md"}:
            path.write_text(
                path.read_text(encoding="utf-8").replace(base_url, redaction),
                encoding="utf-8",
                newline="",
            )


def capture_synthetic_screenshots(base_url: str, directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            for page_number in range(1, 4):
                page.goto(f"{base_url}/page-{page_number}.html")
                page.screenshot(
                    path=directory / f"示例第{page_number}页.png",
                    full_page=True,
                )
        finally:
            browser.close()


def read_csv_rows(output_path: Path) -> tuple[list[str], list[dict[str, str]]]:
    if not output_path.is_file() or output_path.stat().st_size == 0:
        raise AssertionError("命令未生成 CSV 文件")
    with output_path.open(encoding="utf-8", newline="") as csv_file:
        reader = csv.DictReader(csv_file)
        if reader.fieldnames is None:
            raise AssertionError("CSV 缺少表头")
        return reader.fieldnames, list(reader)


def check_summary(
    summary_path: Path, *, pages: int, rows: int, stop_reason: str
) -> str:
    summary = summary_path.read_text(encoding="utf-8")
    for expected in (
        f"实际采集页数：{pages}",
        f"采集行数：{rows}",
        f"停止原因：{stop_reason}",
    ):
        if expected not in summary:
            raise AssertionError(f"来源摘要缺少 {expected!r}：\n{summary}")
    return summary


def check_preview(result: subprocess.CompletedProcess[str]) -> None:
    preview_marker = "表格预览："
    confirmation_prompt = "按 Enter 确认导出"
    for expected in (
        preview_marker,
        "表头：商品 | 分类 | 说明 | 编号",
        "示例行 1：青瓷茶杯",
        confirmation_prompt,
    ):
        if expected not in result.stdout:
            raise AssertionError(f"终端缺少预期内容 {expected!r}\n{result.stdout}")
    if result.stdout.index(preview_marker) > result.stdout.index(confirmation_prompt):
        raise AssertionError("确认提示应出现在表格预览之后")


def check_current_page_choice(base_url: str, output_dir: Path) -> None:
    profile_path = output_dir / "profile-cdp"
    active_port_path = profile_path / "DevToolsActivePort"
    output_path = output_dir / "当前页.csv"
    first_page_url = f"{base_url}/page-choice.html"
    browser_process: subprocess.Popen[bytes] | None = None

    with (
        sync_playwright() as playwright,
        (output_dir / "chromium-cdp.log").open("w") as log,
    ):
        try:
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
                stdout=log,
                stderr=log,
            )
            deadline = time.monotonic() + 15
            while not active_port_path.exists():
                if browser_process.poll() is not None:
                    raise AssertionError("CDP Chromium 提前退出")
                if time.monotonic() >= deadline:
                    raise AssertionError("CDP Chromium 调试端口启动超时")
                time.sleep(0.1)

            port = active_port_path.read_text(encoding="utf-8").splitlines()[0]
            endpoint = f"http://127.0.0.1:{port}"
            inspector = playwright.chromium.connect_over_cdp(endpoint, timeout=10_000)
            page = inspector.contexts[0].pages[0]
            page.goto(first_page_url)
            original_dom = page.content()
            original_url = page.url

            environment = os.environ.copy()
            environment.setdefault(
                "UV_PROJECT_ENVIRONMENT", str(Path(tempfile.gettempdir()) / "venv")
            )
            result = subprocess.run(
                [
                    "uv",
                    "run",
                    "--offline",
                    "--no-sync",
                    "--project",
                    str(PROJECT_ROOT),
                    "browser-pilot",
                    "table-export",
                    "--cdp-url",
                    endpoint,
                    "--out",
                    str(output_path),
                ],
                cwd=PROJECT_ROOT,
                check=False,
                input="2\n\n",
                capture_output=True,
                text=True,
                encoding="utf-8",
                env=environment,
                timeout=60,
            )
            if result.returncode:
                raise AssertionError(
                    "当前 Chromium 页面表格选择失败\n"
                    f"标准输出：\n{result.stdout}\n标准错误：\n{result.stderr}"
                )
            expected_headers = [
                "商品",
                "订单信息 / 订单编号",
                "订单信息 / 实付金额（元）",
                "配送信息 / 收件人",
                "配送信息 / 地址与备注",
                "来源页",
            ]
            for expected in (
                "可见表格：",
                "1. 仓库概览（固定表）",
                "2. 订单明细（第 1 页）",
                "表格预览：订单明细（第 1 页）（#orders-table）",
                "表头：商品 | 订单信息 / 订单编号 | "
                "订单信息 / 实付金额（元） | 配送信息 / 收件人 | "
                "配送信息 / 地址与备注",
                "示例行 1：桂花乌龙茶 | ORD-CN-101 | 128.00 | 林晓 | "
                "杭州市西湖区\n文三路 18 号",
                "按 Enter 确认导出",
            ):
                if expected not in result.stdout:
                    raise AssertionError(
                        f"CDP 表格选择输出缺少 {expected!r}：\n{result.stdout}"
                    )
            if not (
                result.stdout.index("表格预览：")
                < result.stdout.index("按 Enter 确认导出")
            ):
                raise AssertionError("CDP 导出确认必须出现在所选订单表预览之后")

            headers, rows = read_csv_rows(output_path)
            if headers != expected_headers:
                raise AssertionError(f"CDP CSV 合并表头不正确：{headers!r}")
            expected_order_rows = [
                [
                    "桂花乌龙茶",
                    "ORD-CN-101",
                    "128.00",
                    "林晓",
                    "杭州市西湖区\n文三路 18 号",
                ],
                [
                    "青梅蜜饯, 组合装",
                    "ORD-CN-102",
                    "56.50",
                    "周宁",
                    "礼盒, 请轻放\n送达后短信通知",
                ],
            ]
            actual_order_rows = [
                [row[column] for column in expected_headers[:-1]] for row in rows
            ]
            if actual_order_rows != expected_order_rows:
                raise AssertionError(
                    "CDP CSV 中文、逗号、换行或订单内容不正确："
                    f"{actual_order_rows!r}"
                )
            if any(row["来源页"] != first_page_url for row in rows):
                raise AssertionError("CDP CSV 来源页应均为当前已打开第一页")
            identifiers = {value for row in rows for value in row.values()}
            if not {"ORD-CN-101", "ORD-CN-102"}.issubset(identifiers):
                raise AssertionError(f"当前页 CSV 缺少订单：{identifiers!r}")
            if {"ORD-CN-103", "ORD-CN-104"} & identifiers:
                raise AssertionError(f"CSV 包含尚未加载的下一页订单：{identifiers!r}")
            if "杭州仓" in identifiers:
                raise AssertionError("CSV 导出了未选择的仓库概览表")
            csv_text = output_path.read_bytes().decode("utf-8")
            for expected in (
                '"青梅蜜饯, 组合装"',
                '"礼盒, 请轻放\n送达后短信通知"',
                '"杭州市西湖区\n文三路 18 号"',
            ):
                if expected not in csv_text:
                    raise AssertionError(f"UTF-8 CSV 未按规则保存 {expected!r}")
            if page.is_closed() or page.url != original_url:
                raise AssertionError("导出后 Chromium 未保留在原始第一页")
            if page.content() != original_dom:
                raise AssertionError("导出前后源页面 DOM 不一致")
            visible_orders = page.locator("#orders-table tbody").inner_text()
            if "ORD-CN-101" not in visible_orders or "ORD-CN-102" not in visible_orders:
                raise AssertionError("导出后浏览器当前页内容发生变化")
            if "ORD-CN-103" in visible_orders or "ORD-CN-104" in visible_orders:
                raise AssertionError("浏览器在导出时加载了尚未打开的下一页")
            if browser_process.poll() is not None:
                raise AssertionError("导出命令关闭了外部 Chromium")
        finally:
            if browser_process is not None and browser_process.poll() is None:
                browser_process.terminate()
                try:
                    browser_process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    browser_process.kill()
                    browser_process.wait(timeout=5)


def main() -> int:
    parser = argparse.ArgumentParser(description="用真实 Chromium 验证网页表格导出")
    parser.add_argument(
        "--artifacts",
        type=Path,
        help="保存脱敏的 CLI 输出、CSV、摘要和合成页面截图",
    )
    args = parser.parse_args()

    handler = functools.partial(QuietRequestHandler, directory=str(FIXTURE_ROOT))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base_url = f"http://127.0.0.1:{server.server_address[1]}"
        with tempfile.TemporaryDirectory(prefix="browser-pilot-table-export-") as temp_dir:
            private_dir = Path(temp_dir)
            output_dir = args.artifacts.expanduser().resolve() if args.artifacts else private_dir
            output_dir.mkdir(parents=True, exist_ok=True)
            SUBMITTED_REQUESTS.clear()

            check_current_page_choice(base_url, private_dir)

            # 完整三页：通过真实 Chromium 点击两次“下一页”，并核对所有 CSV 字段。
            output_path = output_dir / "完整.csv"
            result = run_export(
                url=f"{base_url}/page-1.html",
                output_path=output_path,
                profile_path=private_dir / "profile-full",
                max_pages=10,
            )
            check_preview(result)
            check_result_status(
                result,
                status_label="完整导出",
                pages=3,
                rows=7,
                output_path=output_path,
                stop_reason=STOP_AT_LAST_PAGE,
            )
            headers, rows = read_csv_rows(output_path)
            expected_headers = [*EXPECTED_HEADERS, "来源页"]
            if headers != expected_headers:
                raise AssertionError(f"CSV 列顺序不正确：{headers!r}")
            actual_rows = [[row[column] for column in EXPECTED_HEADERS] for row in rows]
            if actual_rows != EXPECTED_ROWS:
                raise AssertionError(
                    f"CSV 内容不正确：预期 {EXPECTED_ROWS!r}，实际 {actual_rows!r}"
                )
            expected_sources = [
                f"{base_url}/page-{page_number}.html"
                for page_number, row_count in ((1, 2), (2, 2), (3, 3))
                for _ in range(row_count)
            ]
            if [row["来源页"] for row in rows] != expected_sources:
                raise AssertionError("CSV 行的来源页与实际分页不一致")

            csv_text = output_path.read_text(encoding="utf-8")
            for expected in (
                '"礼品, 节庆"',
                '""单独""',
                '""春日限定""',
                '"瓶口较窄，适合放置\n单枝花。"',
            ):
                if expected not in csv_text:
                    raise AssertionError(f"CSV 未正确转义特殊内容：{expected!r}")
            full_summary = check_summary(
                output_path.with_suffix(".summary.md"),
                pages=3,
                rows=7,
                stop_reason=STOP_AT_LAST_PAGE,
            )
            for page_number, row_count in ((1, 2), (2, 2), (3, 3)):
                page_url = f"{base_url}/page-{page_number}.html"
                if f"{page_number}. `{page_url}`（{row_count} 行）" not in full_summary:
                    raise AssertionError("来源摘要未列出每页网址和行数")
                progress = f"正在采集第 {page_number}/10 页：{page_url}（{row_count} 行）"
                if progress not in result.stdout:
                    raise AssertionError(f"终端缺少逐页进度：{progress}")
            if STOP_AT_LAST_PAGE not in result.stdout:
                raise AssertionError(f"终端未说明末页停止原因：\n{result.stdout}")
            if args.artifacts:
                save_cli_evidence(
                    output_dir,
                    "完整导出",
                    result,
                    base_url=base_url,
                    private_path=private_dir,
                )

            # 页数上限为 1 时，只写起始页两行并明确提示达到上限。
            one_page_path = output_dir / "单页.csv"
            one_page_result = run_export(
                url=f"{base_url}/page-1.html",
                output_path=one_page_path,
                profile_path=private_dir / "profile-one-page",
                max_pages=1,
                expected_exit_code=2,
            )
            check_preview(one_page_result)
            check_result_status(
                one_page_result,
                status_label="未完整导出（部分结果）",
                pages=1,
                rows=2,
                output_path=one_page_path,
                stop_reason=STOP_AT_LIMIT,
            )
            one_headers, one_rows = read_csv_rows(one_page_path)
            if one_headers != expected_headers or len(one_rows) != 2:
                raise AssertionError(
                    f"--max-pages 1 应输出 2 行及原列顺序，实际 {len(one_rows)} 行、{one_headers!r}"
                )
            one_values = [[row[column] for column in EXPECTED_HEADERS] for row in one_rows]
            if one_values != EXPECTED_ROWS[:2] or any(
                row["来源页"] != f"{base_url}/page-1.html" for row in one_rows
            ):
                raise AssertionError("--max-pages 1 的内容或来源页与起始页不一致")
            check_summary(
                one_page_path.with_suffix(".summary.md"),
                pages=1,
                rows=2,
                stop_reason=STOP_AT_LIMIT,
            )
            if STOP_AT_LIMIT not in one_page_result.stdout:
                raise AssertionError(f"终端未说明页数上限停止原因：\n{one_page_result.stdout}")
            if args.artifacts:
                save_cli_evidence(
                    output_dir,
                    "达到页数限制",
                    one_page_result,
                    base_url=base_url,
                    private_path=private_dir,
                )

            # 未显式配置分页控件时，CLI 应只导出一页并明确未验证后续页。
            default_path = output_dir / "默认单页.csv"
            default_result = run_export(
                url=f"{base_url}/page-1.html",
                output_path=default_path,
                profile_path=private_dir / "profile-default-one-page",
                max_pages=None,
                next_selector=None,
            )
            check_preview(default_result)
            check_result_status(
                default_result,
                status_label="单页导出（未验证后续页）",
                pages=1,
                rows=2,
                output_path=default_path,
                stop_reason=STOP_SINGLE_PAGE,
            )
            default_headers, default_rows = read_csv_rows(default_path)
            if default_headers != expected_headers or len(default_rows) != 2:
                raise AssertionError("默认单页路径应保留表头并输出起始页两行")
            if [
                [row[column] for column in EXPECTED_HEADERS] for row in default_rows
            ] != EXPECTED_ROWS[:2]:
                raise AssertionError("默认单页路径输出内容与起始页不一致")
            check_summary(
                default_path.with_suffix(".summary.md"),
                pages=1,
                rows=2,
                stop_reason=STOP_SINGLE_PAGE,
            )
            if args.artifacts:
                save_cli_evidence(
                    output_dir,
                    "默认单页",
                    default_result,
                    base_url=base_url,
                    private_path=private_dir,
                )

            # 表格从第一页切到第二页再回到第一页，网址变化时也不重复写入。
            repeated_path = output_dir / "重复页.csv"
            repeated_result = run_export(
                url=f"{base_url}/repeat.html",
                output_path=repeated_path,
                profile_path=private_dir / "profile-repeat",
                max_pages=3,
                expected_exit_code=2,
            )
            repeated_headers, repeated_rows = read_csv_rows(repeated_path)
            expected_repeat_rows = [
                EXPECTED_ROWS[0],
                EXPECTED_ROWS[1],
                ["测试货品甲", "测试", "模拟的第二页内容。", "SIM-001"],
                ["测试货品乙", "测试", "用于验证重复页。", "SIM-002"],
            ]
            repeated_values = [
                [row[column] for column in EXPECTED_HEADERS] for row in repeated_rows
            ]
            if repeated_headers != expected_headers or repeated_values != expected_repeat_rows:
                raise AssertionError(
                    f"重复页面不应重复写入：{repeated_values!r}"
                )
            check_summary(
                repeated_path.with_suffix(".summary.md"),
                pages=2,
                rows=4,
                stop_reason=STOP_DUPLICATE,
            )
            if STOP_DUPLICATE not in repeated_result.stdout:
                raise AssertionError(f"终端未说明重复页停止原因：\n{repeated_result.stdout}")

            # SPA 先显示加载行再异步补齐，不能把加载提示当成记录写入。
            async_path = output_dir / "延迟加载.csv"
            run_export(
                url=f"{base_url}/async.html",
                output_path=async_path,
                profile_path=private_dir / "profile-async",
                max_pages=2,
                expected_exit_code=2,
            )
            async_headers, async_rows = read_csv_rows(async_path)
            async_values = [
                [row[column] for column in EXPECTED_HEADERS] for row in async_rows
            ]
            expected_async_rows = [
                *EXPECTED_ROWS[:2],
                ["测试货品丙", "测试", "延迟加载后的完整记录。", "SIM-003"],
            ]
            if async_headers != expected_headers or async_values != expected_async_rows:
                raise AssertionError(f"延迟加载后应采集完整记录：{async_values!r}")
            if any("正在加载" in value for row in async_values for value in row):
                raise AssertionError("页面加载提示不应写入 CSV")
            check_summary(
                async_path.with_suffix(".summary.md"),
                pages=2,
                rows=3,
                stop_reason="已达到最大页数限制（2 页）",
            )
            check_result_status(
                # The second page was genuinely collected before the limit exit.
                subprocess.CompletedProcess(
                    args=[], returncode=2, stdout="", stderr=""
                ),
                status_label="未完整导出（部分结果）",
                pages=2,
                rows=3,
                output_path=async_path,
                stop_reason="已达到最大页数限制（2 页）",
            )

            # A selector may match a submit button labeled as pagination; it must
            # be rejected before Chromium can send the form request.
            blocked_path = output_dir / "拒绝提交.csv"
            blocked_result = run_export(
                url=f"{base_url}/submit.html",
                output_path=blocked_path,
                profile_path=output_dir / "profile-submit",
                max_pages=2,
                expect_success=False,
                timeout_seconds=60,
            )
            if blocked_result.returncode == 0 or "表单提交控件" not in blocked_result.stderr:
                raise AssertionError(
                    "表单提交控件应被拒绝并显示中文说明：\n"
                    f"{blocked_result.stdout}\n{blocked_result.stderr}"
                )
            if SUBMITTED_REQUESTS:
                raise AssertionError(f"拒绝提交后仍发送了表单请求：{SUBMITTED_REQUESTS!r}")
            if blocked_path.exists():
                raise AssertionError("拒绝表单提交后不应生成部分 CSV")

            print(
                "表格导出烟测通过：已用真实 Chromium 验证三页、单页、末页禁用按钮、"
                "重复页防护、异步加载、提交按钮拦截及 CSV 特殊字符。"
            )
            return 0
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
