"""用真实 Chromium 验证表格选择、CDP 当前页和 CSV 导出。"""

from __future__ import annotations

import csv
import functools
import hashlib
import http.server
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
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
    max_pages: int,
    expect_success: bool = True,
    timeout_seconds: int = 60,
) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    # uv otherwise creates/uses .venv in the checkout; keep test environments
    # in the factory's temporary directory as required by this workspace.
    environment["UV_PROJECT_ENVIRONMENT"] = str(
        Path(tempfile.gettempdir()) / "venv"
    )
    try:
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
                url,
                "--table-selector",
                "#orders",
                "--next-selector",
                "#next-page",
                "--max-pages",
                str(max_pages),
                "--out",
                str(output_path),
                "--profile",
                str(profile_path),
                "--headless",
            ],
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
    if result.returncode and expect_success:
        raise RuntimeError(
            "表格导出命令失败\n"
            f"标准输出：\n{result.stdout}\n标准错误：\n{result.stderr}"
        )
    return result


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


def check_current_page_choice(
    base_url: str, output_dir: Path, evidence_dir: Path | None = None
) -> Path:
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
                stdout=log,
                stderr=log,
                cwd=output_dir,
                env=browser_environment,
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

            result = run_cdp_export(
                endpoint=endpoint,
                output_path=output_path,
                input_text="2\n\n",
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
                "示例行 1：桂花乌龙茶 | ORD-CN-101 | 128.00 | 测试收件人甲 | "
                "示例地址甲\n测试路 1 号",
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
                    "测试收件人甲",
                    "示例地址甲\n测试路 1 号",
                ],
                [
                    "青梅蜜饯, 组合装",
                    "ORD-CN-102",
                    "56.50",
                    "测试收件人乙",
                    "示例备注, 请轻放\n测试消息通知",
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
                '"示例备注, 请轻放\n测试消息通知"',
                '"示例地址甲\n测试路 1 号"',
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

            screenshot_path = (
                evidence_dir / "当前页-脱敏.png"
                if evidence_dir is not None
                else Path(tempfile.gettempdir()) / "table-csv-export-smoke.png"
            )
            masking_style = page.add_style_tag(
                content="""
                  #orders-table tbody td:nth-child(4),
                  #orders-table tbody td:nth-child(5) {
                    color: transparent !important;
                    text-shadow: none !important;
                    position: relative !important;
                  }
                  #orders-table tbody td:nth-child(4)::after,
                  #orders-table tbody td:nth-child(5)::after {
                    content: "已脱敏";
                    position: absolute;
                    inset: 0;
                    display: grid;
                    place-items: center;
                    color: #202124;
                    background: #e8eaed;
                  }
                """
            )
            try:
                page.screenshot(path=str(screenshot_path), full_page=True)
            finally:
                masking_style.evaluate("style => style.remove()")
            if page.content() != original_dom:
                raise AssertionError("截图脱敏后未还原当前网页 DOM")

            if evidence_dir is not None:
                evidence_dir.mkdir(parents=True, exist_ok=True)
                evidence_csv = evidence_dir / "当前页.csv"
                shutil.copyfile(output_path, evidence_csv)
                preview_text = result.stdout.replace(
                    first_page_url,
                    "http://127.0.0.1:<动态端口>/page-choice.html",
                )
                (evidence_dir / "当前页选择与预览.txt").write_text(
                    preview_text, encoding="utf-8"
                )
                evidence_summary = {
                    "result": "通过",
                    "entrypoint": "browser-pilot table-export --cdp-url",
                    "selected_table": "订单明细（第 1 页）",
                    "selected_table_index": 2,
                    "preview_before_confirmation": True,
                    "csv_encoding": "UTF-8",
                    "csv_headers": headers,
                    "csv_rows": len(rows),
                    "csv_fields_verified": True,
                    "only_current_page_exported": True,
                    "unselected_summary_table_excluded": True,
                    "next_page_rows_excluded": True,
                    "screenshot_masks": ["收件人", "地址与备注"],
                    "artifacts": {
                        "csv": evidence_csv.name,
                        "selection_preview": "当前页选择与预览.txt",
                        "screenshot": screenshot_path.name,
                    },
                }
                for artifact_name in (
                    evidence_csv.name,
                    "当前页选择与预览.txt",
                    screenshot_path.name,
                ):
                    artifact = evidence_dir / artifact_name
                    evidence_summary.setdefault("sha256", {})[
                        artifact_name
                    ] = hashlib.sha256(artifact.read_bytes()).hexdigest()
                (evidence_dir / "烟测核对.json").write_text(
                    json.dumps(
                        evidence_summary,
                        ensure_ascii=False,
                        indent=2,
                    )
                    + "\n",
                    encoding="utf-8",
                )

            empty_page_url = f"{base_url}/empty.html"
            page.goto(empty_page_url)
            empty_page_dom = page.content()
            empty_output_path = output_dir / "无表格.csv"
            empty_result = run_cdp_export(
                endpoint=endpoint,
                output_path=empty_output_path,
                input_text="",
                expect_success=False,
            )
            if (
                empty_result.returncode == 0
                or "当前 Chromium 页面没有可见的 HTML 表格" not in empty_result.stderr
            ):
                raise AssertionError(
                    "无表格页面应显示清晰的中文提示：\n"
                    f"标准输出：\n{empty_result.stdout}\n标准错误：\n{empty_result.stderr}"
                )
            if empty_output_path.exists():
                raise AssertionError("无表格页面不应生成 CSV")
            if page.is_closed() or page.url != empty_page_url:
                raise AssertionError("无表格提示后 Chromium 未保留在原页面")
            if page.content() != empty_page_dom:
                raise AssertionError("无表格提示前后页面 DOM 不一致")
            if browser_process.poll() is not None:
                raise AssertionError("无表格提示关闭了外部 Chromium")
        finally:
            if browser_process is not None and browser_process.poll() is None:
                browser_process.terminate()
                try:
                    browser_process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    browser_process.kill()
                    browser_process.wait(timeout=5)


def run_cdp_export(
    *,
    endpoint: str,
    output_path: Path,
    input_text: str,
    expect_success: bool = True,
) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["UV_PROJECT_ENVIRONMENT"] = str(
        Path(tempfile.gettempdir()) / "venv"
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
        input=input_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=environment,
        timeout=60,
    )
    if result.returncode and expect_success:
        raise AssertionError(
            "当前 Chromium 页面表格导出失败\n"
            f"标准输出：\n{result.stdout}\n标准错误：\n{result.stderr}"
        )
    return result


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description="真实 Chromium 表格导出烟测")
    parser.add_argument(
        "--evidence-dir",
        type=Path,
        help="持久保存脱敏的当前页 CSV、选择预览和核对结果",
    )
    arguments = parser.parse_args()
    evidence_dir = arguments.evidence_dir.resolve() if arguments.evidence_dir else None
    if evidence_dir is not None:
        if evidence_dir.exists() and any(evidence_dir.iterdir()):
            parser.error(f"证据目录必须为空：{evidence_dir}")
        evidence_dir.mkdir(parents=True, exist_ok=True)

    handler = functools.partial(QuietRequestHandler, directory=str(FIXTURE_ROOT))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base_url = f"http://127.0.0.1:{server.server_address[1]}"
        with tempfile.TemporaryDirectory(prefix="browser-pilot-table-export-") as temp_dir:
            output_dir = Path(temp_dir)
            SUBMITTED_REQUESTS.clear()

            screenshot_path = check_current_page_choice(
                base_url, output_dir, evidence_dir=evidence_dir
            )

            # 完整三页：通过真实 Chromium 点击两次“下一页”，并核对所有 CSV 字段。
            output_path = output_dir / "完整.csv"
            result = run_export(
                url=f"{base_url}/page-1.html",
                output_path=output_path,
                profile_path=output_dir / "profile-full",
                max_pages=10,
            )
            check_preview(result)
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

            # 页数上限为 1 时，只写起始页两行并明确提示达到上限。
            one_page_path = output_dir / "单页.csv"
            one_page_result = run_export(
                url=f"{base_url}/page-1.html",
                output_path=one_page_path,
                profile_path=output_dir / "profile-one-page",
                max_pages=1,
            )
            check_preview(one_page_result)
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

            # 表格从第一页切到第二页再回到第一页，网址变化时也不重复写入。
            repeated_path = output_dir / "重复页.csv"
            repeated_result = run_export(
                url=f"{base_url}/repeat.html",
                output_path=repeated_path,
                profile_path=output_dir / "profile-repeat",
                max_pages=3,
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
                profile_path=output_dir / "profile-async",
                max_pages=2,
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
                "表格 CSV 导出烟测通过：已用真实 Chromium 验证当前页多表选择、"
                "无表格提示、页面不变、CSV 特殊字符、分页边界与提交按钮拦截。"
            )
            print(
                "脱敏示例截图："
                f"{screenshot_path}"
            )
            return 0
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
