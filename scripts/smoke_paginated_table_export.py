"""Exercise paginated table export through its installed command-line interface."""

from __future__ import annotations

import argparse
import csv
import functools
import http.server
import os
import shlex
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Sequence
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

PROJECT_ROOT = Path(__file__).resolve().parents[1]
FIXTURE_ROOT = PROJECT_ROOT / "examples" / "paginated-table"
EXPECTED_HEADERS = ["订单编号", "下单时间", "客户", "商品与备注", "金额（元）", "状态"]
EXPECTED_ROWS = [
    ["ORD-2026-1048", "2026-12-12 10:24", "林晓", "青瓷茶具套装 × 1\n礼盒包装", "268.00", "已发货"],
    ["ORD-2026-1049", "2026-12-12 11:07", "周宁, 杭州", '客户备注: "请在周五前送达", 外箱请勿折叠。', "89.50", "待发货"],
    ["ORD-2026-1050", "2026-12-12 13:42", "陈雨", "手工棉麻桌布 × 2\n颜色：米白", "316.00", "已完成"],
    ["ORD-2026-1051", "2026-12-12 15:16", "赵可欣", '桂花乌龙茶 × 3\n备注: "分装成三袋"', "174.00", "已付款"],
    ["ORD-2026-1052", "2026-12-13 08:53", "吴先生", "旅行保温杯 × 1, 茶滤 × 1\n请与旧订单合并寄出。", "152.00", "处理中"],
    ["ORD-2026-1053", "2026-12-13 09:31", "许岚, 宁波", '蓝染围巾 × 1\n备注: "生日礼物，请附卡片"', "229.00", "已发货"],
    ["ORD-2026-1054", "2026-12-13 14:05", "黄子墨", "茶点礼盒 × 2\n收件地址：杭州市上城区", "198.00", "待确认"],
]
SOURCE_FIELD = "来源页"
STOP_AT_LIMIT = "已达到最大页数限制（2 页）"
STOP_SINGLE_PAGE = "未配置下一页选择器，仅采集当前页，未验证后续页"
STOP_MISSING_NEXT = "未找到可见的下一页控件，无法确认已到末页"
STOP_FAILED_NEXT = "点击下一页后表格内容未变化或未稳定，已停止以避免重复采集"


class FixtureRequestHandler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self) -> None:
        request_path = urlsplit(self.path).path
        if request_path in {"/page-3.html", "/failed-next.html"}:
            page_number = "3" if request_path == "/page-3.html" else "1"
            page = (FIXTURE_ROOT / f"page-{page_number}.html").read_text(
                encoding="utf-8"
            )
            if request_path == "/page-3.html":
                previous_control = (
                    '<span id="next-page" class="muted" aria-disabled="true">'
                    "已是最后一页</span>"
                )
                replacement = (
                    '<button id="next-page" type="button" disabled '
                    'aria-label="下一页">已是最后一页</button>'
                )
            else:
                previous_control = (
                    '<a id="next-page" href="page-2.html" rel="next">下一页</a>'
                )
                replacement = '<button id="next-page" type="button">下一页</button>'
            if previous_control not in page:
                raise RuntimeError(f"Could not adapt the fixture control for {request_path}")
            payload = page.replace(previous_control, replacement, 1).encode("utf-8")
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
    next_selector: str | None = "#next-page",
    max_pages: int | None = 10,
    expected_exit_code: int = 0,
) -> subprocess.CompletedProcess[str]:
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
        env=os.environ.copy(),
        timeout=60,
    )
    if result.returncode != expected_exit_code:
        raise AssertionError(
            f"CLI exit code mismatch for {url}: expected {expected_exit_code}, "
            f"got {result.returncode}\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return result


def scrub(value: str, base_url: str, profile_path: Path) -> str:
    return value.replace(base_url, "http://127.0.0.1:<local-port>").replace(
        str(profile_path), "<temporary Chromium profile>"
    )


def save_cli_evidence(
    directory: Path,
    name: str,
    result: subprocess.CompletedProcess[str],
    *,
    base_url: str,
    profile_path: Path,
) -> None:
    command = shlex.join(result.args)
    (directory / f"{name}.command.txt").write_text(
        scrub(command, base_url, profile_path) + "\n", encoding="utf-8"
    )
    for suffix, value in (("stdout", result.stdout), ("stderr", result.stderr)):
        (directory / f"{name}.{suffix}.txt").write_text(
            scrub(value, base_url, profile_path), encoding="utf-8"
        )
    (directory / f"{name}.exit-code.txt").write_text(
        f"{result.returncode}\n", encoding="utf-8"
    )


def read_csv(output_path: Path) -> tuple[list[str], list[dict[str, str]]]:
    if not output_path.is_file() or output_path.stat().st_size == 0:
        raise AssertionError(f"CSV was not created: {output_path}")
    with output_path.open(encoding="utf-8", newline="") as csv_file:
        reader = csv.DictReader(csv_file)
        if reader.fieldnames is None:
            raise AssertionError(f"CSV has no header: {output_path}")
        return reader.fieldnames, list(reader)


def verify_csv(
    output_path: Path,
    *,
    expected_rows: Sequence[Sequence[str]],
    base_url: str,
) -> None:
    headers, rows = read_csv(output_path)
    if headers != [*EXPECTED_HEADERS, SOURCE_FIELD]:
        raise AssertionError(f"Unexpected CSV headers: {headers!r}")
    actual_values = [[row[column] for column in EXPECTED_HEADERS] for row in rows]
    if actual_values != [list(row) for row in expected_rows]:
        raise AssertionError(f"Unexpected CSV data in {output_path}: {actual_values!r}")
    if any(row[SOURCE_FIELD] != base_url + "/index.html" for row in rows):
        if any(not row[SOURCE_FIELD].startswith(base_url + "/") for row in rows):
            raise AssertionError(f"CSV source URLs are not from the fixture: {rows!r}")


def scrub_csv(output_path: Path, base_url: str) -> None:
    headers, rows = read_csv(output_path)
    for row in rows:
        row[SOURCE_FIELD] = row[SOURCE_FIELD].replace(
            base_url, "http://127.0.0.1:<local-port>"
        )
    with output_path.open("w", encoding="utf-8", newline="") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=headers, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    summary_path = output_path.with_suffix(".summary.md")
    if summary_path.exists():
        summary_path.write_text(
            summary_path.read_text(encoding="utf-8").replace(
                base_url, "http://127.0.0.1:<local-port>"
            ),
            encoding="utf-8",
        )


def check_summary(
    output_path: Path, *, pages: int, rows: int, stop_reason: str, status: str
) -> None:
    summary_path = output_path.with_suffix(".summary.md")
    summary = summary_path.read_text(encoding="utf-8")
    for expected in (
        f"采集状态：{status}",
        f"实际采集页数：{pages}",
        f"采集行数：{rows}",
        f"停止原因：{stop_reason}",
    ):
        if expected not in summary:
            raise AssertionError(f"Summary missing {expected!r}:\n{summary}")


def check_cli(
    result: subprocess.CompletedProcess[str],
    *,
    status_label: str,
    pages: int,
    rows: int,
    stop_reason: str,
    output_path: Path,
) -> None:
    expected = (
        f"{status_label}：共 {pages} 页、{rows} 行。",
        f"CSV 文件：{output_path.resolve()}",
        f"停止原因：{stop_reason}",
    )
    for value in expected:
        if value not in result.stdout:
            raise AssertionError(f"CLI output missing {value!r}:\n{result.stdout}")


def take_screenshots(base_url: str, directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            page.goto(f"{base_url}/page-1.html", wait_until="domcontentloaded")
            for page_number in range(1, 4):
                page.screenshot(
                    path=directory / f"page-{page_number}.png", full_page=True
                )
                if page_number < 3:
                    previous_text = page.locator("#orders").inner_text()
                    page.locator("#next-page").click(timeout=5_000)
                    page.wait_for_function(
                        "({previous}) => document.querySelector('#orders')?.innerText !== previous",
                        arg={"previous": previous_text},
                        timeout=5_000,
                    )
        finally:
            browser.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--artifacts", type=Path, required=True)
    args = parser.parse_args()
    if not (FIXTURE_ROOT / "page-1.html").is_file():
        raise FileNotFoundError(f"Paginated table fixture is missing: {FIXTURE_ROOT / 'page-1.html'}")
    artifacts = args.artifacts.expanduser().resolve()
    artifacts.mkdir(parents=True, exist_ok=True)

    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0),
        functools.partial(FixtureRequestHandler, directory=str(FIXTURE_ROOT)),
    )
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    try:
        base_url = f"http://127.0.0.1:{server.server_address[1]}"
        tmp_root = Path(tempfile.gettempdir())
        with tempfile.TemporaryDirectory(
            prefix=".paginated-table-export-", dir=tmp_root
        ) as temporary_dir:
            private_dir = Path(temporary_dir)
            fixture_url = f"{base_url}/page-1.html"
            scenarios = (
                {
                    "name": "complete-three-pages",
                    "filename": "complete-three-pages.csv",
                    "url": fixture_url,
                    "next_selector": "#next-page",
                    "max_pages": 10,
                    "expected_exit": 0,
                    "status": "完整导出",
                    "pages": 3,
                    "rows": 7,
                    "reason": "下一页按钮不可用，已到末页",
                    "expected_data": EXPECTED_ROWS,
                },
                {
                    "name": "max-two-pages",
                    "filename": "max-two-pages.csv",
                    "url": fixture_url,
                    "next_selector": "#next-page",
                    "max_pages": 2,
                    "expected_exit": 2,
                    "status": "未完整导出（部分结果）",
                    "pages": 2,
                    "rows": 5,
                    "reason": STOP_AT_LIMIT,
                    "expected_data": EXPECTED_ROWS[:5],
                },
                {
                    "name": "default-single-page",
                    "filename": "default-single-page.csv",
                    "url": fixture_url,
                    "next_selector": None,
                    "max_pages": None,
                    "expected_exit": 0,
                    "status": "单页导出（未验证后续页）",
                    "pages": 1,
                    "rows": 3,
                    "reason": STOP_SINGLE_PAGE,
                    "expected_data": EXPECTED_ROWS[:3],
                },
                {
                    "name": "invalid-next-control",
                    "filename": "invalid-next-control.csv",
                    "url": fixture_url,
                    "next_selector": "#missing-next-page",
                    "max_pages": 3,
                    "expected_exit": 2,
                    "status": "未完整导出（部分结果）",
                    "pages": 1,
                    "rows": 3,
                    "reason": STOP_MISSING_NEXT,
                    "expected_data": EXPECTED_ROWS[:3],
                },
                {
                    "name": "failed-next-click",
                    "filename": "failed-next-click.csv",
                    "url": f"{base_url}/failed-next.html",
                    "next_selector": "#next-page",
                    "max_pages": 3,
                    "expected_exit": 2,
                    "status": "未完整导出（部分结果）",
                    "pages": 1,
                    "rows": 3,
                    "reason": STOP_FAILED_NEXT,
                    "expected_data": EXPECTED_ROWS[:3],
                },
            )

            for scenario in scenarios:
                output_path = artifacts / str(scenario["filename"])
                profile_path = private_dir / f"profile-{scenario['name']}"
                result = run_export(
                    url=str(scenario["url"]),
                    output_path=output_path,
                    profile_path=profile_path,
                    next_selector=scenario["next_selector"],
                    max_pages=scenario["max_pages"],
                    expected_exit_code=int(scenario["expected_exit"]),
                )
                check_cli(
                    result,
                    status_label=str(scenario["status"]),
                    pages=int(scenario["pages"]),
                    rows=int(scenario["rows"]),
                    stop_reason=str(scenario["reason"]),
                    output_path=output_path,
                )
                verify_csv(
                    output_path,
                    expected_rows=scenario["expected_data"],
                    base_url=base_url,
                )
                check_summary(
                    output_path,
                    pages=int(scenario["pages"]),
                    rows=int(scenario["rows"]),
                    stop_reason=str(scenario["reason"]),
                    status=str(scenario["status"]),
                )
                save_cli_evidence(
                    artifacts,
                    str(scenario["name"]),
                    result,
                    base_url=base_url,
                    profile_path=profile_path,
                )
                scrub_csv(output_path, base_url)

            take_screenshots(base_url, artifacts / "screenshots")
        print(f"Paginated table export smoke passed; evidence: {artifacts}")
        return 0
    finally:
        server.shutdown()
        server.server_close()
        server_thread.join(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
