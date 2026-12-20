#!/usr/bin/env python3
"""用真实 Chromium 和正式 CLI 验证分页表格 CSV 导出。"""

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
import time
import traceback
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
STOP_AT_LIMIT_2 = "已达到最大页数限制（2 页）"
STOP_WITHOUT_PAGINATION = "未配置下一页选择器，仅采集当前页"
STOP_AT_LAST_PAGE = "下一页按钮不可用，已到末页"
STOP_UNCHANGED = "点击下一页后表格内容未变化，已停止以避免重复采集"


class FixtureHandler(http.server.SimpleHTTPRequestHandler):
    """Serve the checked-in three-page fixture and an unchanged-page fixture."""

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, directory=str(FIXTURE_ROOT), **kwargs)

    def do_GET(self) -> None:
        request_path = urlsplit(self.path).path
        if request_path in {"/duplicate-1.html", "/duplicate-2.html"}:
            page_number = request_path.removeprefix("/duplicate-").removesuffix(".html")
            is_first_page = page_number == "1"
            next_control = (
                '<button id="next-page" type="button" '
                'onclick="window.location.href=\'/duplicate-2.html\'">下一页</button>'
                if is_first_page
                else '<button id="next-page" type="button" disabled>已是最后一页</button>'
            )
            body = f"""<!doctype html>
              <html lang="zh-CN"><meta charset="utf-8">
              <title>合法重复记录 · 第 {page_number} 页</title><body>
              <table id="orders">
                <thead><tr><th>商品</th><th>分类</th><th>说明</th><th>编号</th></tr></thead>
                <tbody><tr><td>重复合法商品</td><td>日用品</td>
                  <td>两页均出现的有效记录。</td><td>DUP-001</td></tr></tbody>
              </table>
              {next_control}
              </body></html>""".encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if request_path != "/stalled.html":
            super().do_GET()
            return

        body = """<!doctype html>
          <html lang="zh-CN"><meta charset="utf-8">
          <title>未更新的分页表格</title><body>
          <h1>未更新的分页表格</h1>
          <table id="orders">
            <thead><tr><th>商品</th><th>分类</th><th>说明</th><th>编号</th></tr></thead>
            <tbody><tr><td>待处理订单</td><td>测试</td>
              <td>点击后表格保持不变。</td><td>STUCK-001</td></tr></tbody>
          </table>
          <button id="next-page" type="button">下一页</button>
          </body></html>""".encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


def _create_artifact_tree(output_dir: str | Path | None = None) -> Path:
    if output_dir is None:
        artifact_root = Path(
            tempfile.mkdtemp(
                prefix="browser-pilot-paginated-table-csv-",
                dir=tempfile.gettempdir(),
            )
        )
    else:
        artifact_root = Path(output_dir).expanduser().resolve()
        artifact_root.mkdir(parents=True, exist_ok=True)
        if any(artifact_root.iterdir()):
            raise ValueError(f"审查产物目录必须为空：{artifact_root}")
    for name in ("commands", "stdout", "stderr", "csv", "screenshots", "profiles"):
        (artifact_root / name).mkdir()
    (artifact_root / "README.txt").write_text(
        "本目录由 scripts/smoke_paginated_table_csv.py 生成，供独立审查。\n"
        "commands/ 保存正式 CLI 的命令行和 stdin；stdout/ 与 stderr/ 保存逐次输出；\n"
        "csv/ 保存 CLI 原样生成的 CSV 与采集摘要；screenshots/ 保存真实 Chromium 翻页截图；\n"
        "profiles/ 是 CLI 使用的临时持久化 Chromium 用户目录。\n",
        encoding="utf-8",
    )
    return artifact_root


def run_export(
    *,
    artifact_root: Path,
    base_url: str,
    name: str,
    path: str,
    max_pages: int | None,
    with_next: bool,
    expected_returncode: int = 0,
) -> subprocess.CompletedProcess[str]:
    output_path = artifact_root / "csv" / f"{name}.csv"
    command = [
        "browser-pilot",
        "table-export",
        f"{base_url}{path}",
        "--table-selector",
        "#orders",
    ]
    if with_next:
        command.extend(["--next-selector", "#next-page"])
    if max_pages is not None:
        command.extend(["--max-pages", str(max_pages)])
    command.extend(
        [
            "--out",
            str(output_path),
            "--profile",
            str(artifact_root / "profiles" / "cli"),
            "--headless",
        ]
    )

    (artifact_root / "commands" / f"{name}.txt").write_text(
        f"cwd: {PROJECT_ROOT}\n"
        f"PATH: {os.environ.get('PATH', '')}\n"
        f"command: {shlex.join(command)}\n"
        "stdin: 回车确认（一个换行符）\n",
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
        raise RuntimeError(f"CLI 超时：{name}\n标准输出：\n{stdout}\n标准错误：\n{stderr}") from exc

    (artifact_root / "stdout" / f"{name}.txt").write_text(
        result.stdout, encoding="utf-8"
    )
    (artifact_root / "stderr" / f"{name}.txt").write_text(
        result.stderr, encoding="utf-8"
    )
    if result.returncode != expected_returncode:
        raise AssertionError(
            f"{name} CLI 退出码应为 {expected_returncode}，实际为 {result.returncode}\n"
            f"标准输出：\n{result.stdout}\n标准错误：\n{result.stderr}"
        )
    return result


def _captured_text(value: str | bytes | None) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value or ""


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]], list[list[str]]]:
    if not path.is_file() or path.stat().st_size == 0:
        raise AssertionError(f"CLI 未生成非空 CSV：{path}")
    with path.open(encoding="utf-8", newline="") as csv_file:
        reader = csv.DictReader(csv_file)
        if reader.fieldnames is None:
            raise AssertionError(f"CSV 缺少表头：{path}")
        rows = list(reader)
    with path.open(encoding="utf-8", newline="") as csv_file:
        records = list(csv.reader(csv_file))
    return reader.fieldnames, rows, records


def check_summary(
    csv_path: Path, *, pages: int, rows: int, stop_reason: str
) -> str:
    summary_path = csv_path.with_suffix(".summary.md")
    if not summary_path.is_file():
        raise AssertionError(f"CLI 未生成采集摘要：{summary_path}")
    summary = summary_path.read_text(encoding="utf-8")
    for expected in (
        f"实际采集页数：{pages}",
        f"采集行数：{rows}",
        f"停止原因：{stop_reason}",
    ):
        if expected not in summary:
            raise AssertionError(f"摘要缺少 {expected!r}：\n{summary}")
    return summary


def capture_pagination_screenshots(base_url: str, artifact_root: Path) -> None:
    """Capture the actual page sequence as a reviewer-facing visual record."""
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 900})
            for page_number in range(1, 4):
                page.goto(f"{base_url}/page-{page_number}.html", wait_until="load")
                page.locator("#orders").wait_for(state="visible")
                page.screenshot(
                    path=str(artifact_root / "screenshots" / f"page-{page_number}.png"),
                    full_page=True,
                )
                if page_number < 3:
                    page.locator("#next-page").click()
                    page.wait_for_url(f"**/page-{page_number + 1}.html")
            if page.locator("#next-page").is_enabled():
                raise AssertionError("第三页的下一页按钮应禁用")
            page.goto(f"{base_url}/stalled.html", wait_until="load")
            page.screenshot(
                path=str(artifact_root / "screenshots" / "stalled-page.png"),
                full_page=True,
            )
        finally:
            browser.close()


def check_full_export(artifact_root: Path, base_url: str) -> None:
    output_path = artifact_root / "csv" / "complete-three-pages.csv"
    result = run_export(
        artifact_root=artifact_root,
        base_url=base_url,
        name="complete-three-pages",
        path="/page-1.html",
        max_pages=10,
        with_next=True,
    )
    headers, rows, records = read_csv(output_path)
    expected_headers = [*EXPECTED_HEADERS, "来源页"]
    if headers != expected_headers:
        raise AssertionError(f"完整导出表头不正确：{headers!r}")
    if len(records) != len(EXPECTED_ROWS) + 1 or records.count(headers) != 1:
        raise AssertionError("三页 CSV 必须恰有一条表头记录和七条数据记录")
    actual_rows = [[row[column] for column in EXPECTED_HEADERS] for row in rows]
    if actual_rows != EXPECTED_ROWS:
        raise AssertionError(f"完整导出数据不正确：{actual_rows!r}")
    expected_sources = [
        f"{base_url}/page-{page_number}.html"
        for page_number, row_count in ((1, 2), (2, 2), (3, 3))
        for _ in range(row_count)
    ]
    if [row["来源页"] for row in rows] != expected_sources:
        raise AssertionError("完整导出的来源页与实际分页不一致")
    csv_text = output_path.read_text(encoding="utf-8")
    for expected in (
        '"礼品, 节庆"',
        '""单独""',
        '""春日限定""',
        '"瓶口较窄，适合放置\n单枝花。"',
    ):
        if expected not in csv_text:
            raise AssertionError(f"CSV 特殊字符转义不正确：{expected!r}")
    check_summary(
        output_path,
        pages=3,
        rows=7,
        stop_reason=STOP_AT_LAST_PAGE,
    )
    if STOP_AT_LAST_PAGE not in result.stdout:
        raise AssertionError(f"完整导出未正常说明末页停止：\n{result.stdout}")
    for page_number, row_count in ((1, 2), (2, 2), (3, 3)):
        expected = (
            f"正在采集第 {page_number}/10 页："
            f"{base_url}/page-{page_number}.html（{row_count} 行）"
        )
        if expected not in result.stdout:
            raise AssertionError(f"CLI 缺少分页进度 {expected!r}")


def check_two_page_limit(artifact_root: Path, base_url: str) -> None:
    output_path = artifact_root / "csv" / "two-page-limit.csv"
    result = run_export(
        artifact_root=artifact_root,
        base_url=base_url,
        name="two-page-limit",
        path="/page-1.html",
        max_pages=2,
        with_next=True,
        expected_returncode=1,
    )
    headers, rows, records = read_csv(output_path)
    if headers != [*EXPECTED_HEADERS, "来源页"] or len(rows) != 4:
        raise AssertionError(f"两页限制应输出四条数据：{headers!r}、{len(rows)} 行")
    if [row["商品"] for row in rows] != [row[0] for row in EXPECTED_ROWS[:4]]:
        raise AssertionError("两页限制输出了错误的商品或越过页数限制")
    if any("CN-005" in record for record in records):
        raise AssertionError("两页限制不应包含第三页数据")
    check_summary(output_path, pages=2, rows=4, stop_reason=STOP_AT_LIMIT_2)
    summary = output_path.with_suffix(".summary.md").read_text(encoding="utf-8")
    if (
        STOP_AT_LIMIT_2 not in result.stdout
        or "采集未完成（部分结果）" not in result.stdout
        or "采集状态：部分结果（未完成）" not in summary
        or "页数上限截断：是" not in summary
    ):
        raise AssertionError(f"CLI 未明确报告页数上限导致的部分提取：\n{result.stdout}\n{summary}")


def check_duplicate_rows(artifact_root: Path, base_url: str) -> None:
    output_path = artifact_root / "csv" / "duplicate-rows.csv"
    run_export(
        artifact_root=artifact_root,
        base_url=base_url,
        name="duplicate-rows",
        path="/duplicate-1.html",
        max_pages=3,
        with_next=True,
    )
    headers, rows, _ = read_csv(output_path)
    expected_row = {
        "商品": "重复合法商品",
        "分类": "日用品",
        "说明": "两页均出现的有效记录。",
        "编号": "DUP-001",
    }
    if headers != [*EXPECTED_HEADERS, "来源页"] or len(rows) != 2:
        raise AssertionError(f"合法重复行必须原样保留两次：{headers!r}、{rows!r}")
    if [
        {column: row[column] for column in EXPECTED_HEADERS}
        for row in rows
    ] != [expected_row, expected_row]:
        raise AssertionError(f"合法重复行的值不正确：{rows!r}")
    if [row["来源页"] for row in rows] != [
        f"{base_url}/duplicate-1.html",
        f"{base_url}/duplicate-2.html",
    ]:
        raise AssertionError(f"合法重复行的来源页未分别保留：{rows!r}")
    check_summary(
        output_path,
        pages=2,
        rows=2,
        stop_reason=STOP_AT_LAST_PAGE,
    )


def check_last_page(artifact_root: Path, base_url: str) -> None:
    output_path = artifact_root / "csv" / "last-page.csv"
    result = run_export(
        artifact_root=artifact_root,
        base_url=base_url,
        name="last-page",
        path="/page-3.html",
        max_pages=5,
        with_next=True,
    )
    headers, rows, _ = read_csv(output_path)
    if headers != [*EXPECTED_HEADERS, "来源页"] or len(rows) != 3:
        raise AssertionError("末页导出应包含第三页的三条数据")
    if [row[column] for row in rows for column in EXPECTED_HEADERS] != [
        value for row in EXPECTED_ROWS[4:] for value in row
    ]:
        raise AssertionError("末页导出内容不正确")
    check_summary(output_path, pages=1, rows=3, stop_reason=STOP_AT_LAST_PAGE)
    if STOP_AT_LAST_PAGE not in result.stdout:
        raise AssertionError("CLI 未将禁用的下一页按钮识别为末页")


def check_unchanged_page(artifact_root: Path, base_url: str) -> None:
    output_path = artifact_root / "csv" / "unchanged-page.csv"
    result = run_export(
        artifact_root=artifact_root,
        base_url=base_url,
        name="unchanged-page",
        path="/stalled.html",
        max_pages=3,
        with_next=True,
        expected_returncode=1,
    )
    headers, rows, _ = read_csv(output_path)
    expected_headers = [*EXPECTED_HEADERS, "来源页"]
    if headers != expected_headers or len(rows) != 1:
        raise AssertionError("分页未更新时必须诚实保留已采集的一行数据")
    if rows[0]["商品"] != "待处理订单" or rows[0]["编号"] != "STUCK-001":
        raise AssertionError(f"未更新场景的部分 CSV 不正确：{rows!r}")
    if rows[0]["来源页"] != f"{base_url}/stalled.html":
        raise AssertionError("未更新场景的部分 CSV 缺少真实来源页")
    check_summary(output_path, pages=1, rows=1, stop_reason=STOP_UNCHANGED)
    if STOP_UNCHANGED not in result.stdout or "采集未完成" not in result.stdout:
        raise AssertionError(f"CLI 未诚实报告分页未完成：\n{result.stdout}")


def check_legacy_single_page(artifact_root: Path, base_url: str) -> None:
    output_path = artifact_root / "csv" / "legacy-single-page.csv"
    run_export(
        artifact_root=artifact_root,
        base_url=base_url,
        name="legacy-single-page",
        path="/page-1.html",
        max_pages=None,
        with_next=False,
    )
    headers, rows, _ = read_csv(output_path)
    if headers != [*EXPECTED_HEADERS, "来源页"] or len(rows) != 2:
        raise AssertionError("未配置分页参数的单页导出应保持原有两行行为")
    if [row[column] for row in rows for column in EXPECTED_HEADERS] != [
        value for row in EXPECTED_ROWS[:2] for value in row
    ]:
        raise AssertionError("旧式单页导出内容不正确")
    check_summary(output_path, pages=1, rows=2, stop_reason=STOP_WITHOUT_PAGINATION)


def write_manifest(artifact_root: Path) -> None:
    content = [
        "# 分页表格 CSV 烟测产物",
        "",
        "每个场景在 commands/ 中记录正式 CLI 命令和 stdin；stdout/ 与 stderr/ 保存完整输出。",
        "csv/ 中的文件由 CLI 直接生成；未更新场景保留了非零退出时的一行部分结果。",
        "screenshots/ 中的 PNG 来自真实 Chromium 加载并翻页后的页面。",
        "profiles/ 为 smoke CLI 使用的隔离 Chromium 持久化配置目录。",
        "",
        "## 文件",
        "",
    ]
    for path in sorted(artifact_root.rglob("*")):
        relative = path.relative_to(artifact_root)
        if "profiles" in relative.parts:
            continue
        if path.is_file() and relative.as_posix() != "MANIFEST.md":
            content.append(f"- `{relative.as_posix()}`")
    content.extend(["", "profiles/ 中的 Chromium 内部文件未逐项列出。", ""])
    (artifact_root / "MANIFEST.md").write_text("\n".join(content), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="运行真实 Chromium 分页表格 CSV 烟测")
    parser.add_argument("--out", type=Path, help="保存审查产物的空目录")
    args = parser.parse_args()
    artifact_root = _create_artifact_tree(args.out)
    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), functools.partial(FixtureHandler)
    )
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    base_url = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        capture_pagination_screenshots(base_url, artifact_root)
        check_full_export(artifact_root, base_url)
        check_two_page_limit(artifact_root, base_url)
        check_duplicate_rows(artifact_root, base_url)
        check_last_page(artifact_root, base_url)
        check_unchanged_page(artifact_root, base_url)
        check_legacy_single_page(artifact_root, base_url)
        write_manifest(artifact_root)
        print("分页表格 CSV 烟测通过：完整三页、合法重复行、页数限制、末页停止、未更新部分结果及旧式单页导出。")
        print(f"审查产物目录：{artifact_root}")
        print("目录结构：")
        for path in sorted(artifact_root.rglob("*")):
            relative = path.relative_to(artifact_root)
            if "profiles" in relative.parts:
                if relative.parts == ("profiles",):
                    print("  profiles/ (Chromium profile contents omitted)")
                continue
            print(f"  {relative.as_posix()}{'/' if path.is_dir() else ''}")
        return 0
    except Exception:
        (artifact_root / "FAILURE.txt").write_text(
            traceback.format_exc(), encoding="utf-8"
        )
        print(f"烟测失败；已有审查产物保留在：{artifact_root}")
        raise
    finally:
        server.shutdown()
        server.server_close()
        server_thread.join(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
