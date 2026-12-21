#!/usr/bin/env python3
"""用真实 Chromium 和正式 CLI 验证分页表格 CSV 导出。"""

from __future__ import annotations

import csv
import functools
import http.server
import os
import shutil
import shlex
import subprocess
import sys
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
STOP_AT_LIMIT_2 = "已达到最大页数限制（2 页），仍可能有后续页面"
STOP_AT_LIMIT_1 = "已达到最大页数限制（1 页），仍可能有后续页面"
STOP_AT_LAST_PAGE = "下一页按钮不可用，已到末页"
STOP_UNCHANGED = "点击下一页后第 2 页表格内容未变化，已停止以避免重复采集"
STOP_CURRENT_PAGE = "未配置下一页选择器，仅采集当前页"


class FixtureHandler(http.server.SimpleHTTPRequestHandler):
    """Serve checked-in pages plus focused pagination regression fixtures."""

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, directory=str(FIXTURE_ROOT), **kwargs)

    def do_GET(self) -> None:
        route = urlsplit(self.path).path
        if route == "/stalled.html":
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
              </body></html>"""
        elif route in {"/duplicate-1.html", "/duplicate-2.html"}:
            is_first_page = route == "/duplicate-1.html"
            unique_row = (
                "<tr><td>甲页商品</td><td>测试</td><td>第一页独有。</td><td>REP-002</td></tr>"
                if is_first_page
                else "<tr><td>乙页商品</td><td>测试</td><td>第二页独有。</td><td>REP-003</td></tr>"
            )
            next_control = (
                '<button id="next-page" type="button" '
                'onclick="window.location.href=\'duplicate-2.html\'">下一页</button>'
                if is_first_page
                else '<button id="next-page" type="button" disabled>已是最后一页</button>'
            )
            body = f"""<!doctype html>
              <html lang="zh-CN"><meta charset="utf-8">
              <title>跨页重复行测试</title><body>
              <table id="orders">
                <thead><tr><th>商品</th><th>分类</th><th>说明</th><th>编号</th></tr></thead>
                <tbody>
                  <tr><td>重复商品</td><td>测试</td><td>此行会出现在两个不同页面。</td><td>REP-001</td></tr>
                  {unique_row}
                </tbody>
              </table>
              {next_control}
              </body></html>"""
        else:
            super().do_GET()
            return

        encoded_body = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded_body)))
        self.end_headers()
        self.wfile.write(encoded_body)

    def log_message(self, format: str, *args: object) -> None:
        pass


def _create_artifact_tree() -> Path:
    artifact_root = Path(
        tempfile.mkdtemp(
            prefix="browser-pilot-paginated-table-csv-",
            dir=tempfile.gettempdir(),
        )
    )
    for name in ("commands", "stdout", "stderr", "csv", "screenshots", "profiles"):
        (artifact_root / name).mkdir()
    (artifact_root / "README.txt").write_text(
        "本目录由 scripts/smoke_paginated_table_csv.py 生成，供独立审查。\n"
        "commands/ 保存正式 CLI 的命令行和 stdin；stdout/ 与 stderr/ 保存逐次输出；\n"
        "csv/ 保存 CLI 原样生成的 CSV 与采集摘要；screenshots/ 保存真实 Chromium 翻页截图；\n"
        "CLI 每次运行都使用隔离的临时 Chromium 用户目录，并在命令结束后删除。\n",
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
    table_selector: str = "#orders",
    expected_returncode: int = 0,
) -> subprocess.CompletedProcess[str]:
    output_path = artifact_root / "csv" / f"{name}.csv"
    command = [
        "browser-pilot",
        "table-export",
        f"{base_url}{path}",
        "--table-selector",
        table_selector,
    ]
    if with_next:
        command.extend(["--next-selector", "#next-page"])
    if max_pages is not None:
        command.extend(["--max-pages", str(max_pages)])
    profile_path = artifact_root / "profiles" / name
    profile_path.mkdir(parents=True, exist_ok=True)
    command.extend(
        ["--out", str(output_path), "--profile", str(profile_path), "--headless"]
    )

    (artifact_root / "commands" / f"{name}.txt").write_text(
        "cwd: <PROJECT_ROOT>\n"
        f"command: {_redact_text(shlex.join(command), artifact_root)}\n"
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
        stdout = _redact_text(_captured_text(exc.stdout), artifact_root)
        stderr = _redact_text(_captured_text(exc.stderr), artifact_root)
        (artifact_root / "stdout" / f"{name}.txt").write_text(stdout, encoding="utf-8")
        (artifact_root / "stderr" / f"{name}.txt").write_text(stderr, encoding="utf-8")
        raise RuntimeError(f"CLI 超时：{name}\n标准输出：\n{stdout}\n标准错误：\n{stderr}") from exc
    finally:
        shutil.rmtree(profile_path, ignore_errors=True)

    stdout = _redact_text(result.stdout, artifact_root)
    stderr = _redact_text(result.stderr, artifact_root)
    (artifact_root / "stdout" / f"{name}.txt").write_text(
        stdout, encoding="utf-8"
    )
    (artifact_root / "stderr" / f"{name}.txt").write_text(
        stderr, encoding="utf-8"
    )
    if result.returncode != expected_returncode:
        raise AssertionError(
            f"{name} CLI 退出码应为 {expected_returncode}，实际为 {result.returncode}\n"
            f"标准输出：\n{stdout}\n标准错误：\n{stderr}"
        )
    return subprocess.CompletedProcess(
        result.args,
        result.returncode,
        stdout=stdout,
        stderr=stderr,
    )


def _captured_text(value: str | bytes | None) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value or ""


def _redact_text(value: str, artifact_root: Path) -> str:
    redactions = {
        os.environ.get("PATH", ""): "<PATH_REDACTED>",
        str(Path.home()): "<HOME_REDACTED>",
        str(PROJECT_ROOT): "<PROJECT_ROOT>",
        str(artifact_root): "<ARTIFACT_ROOT>",
    }
    for sensitive_value, replacement in sorted(
        redactions.items(), key=lambda item: len(item[0]), reverse=True
    ):
        if sensitive_value:
            value = value.replace(sensitive_value, replacement)
    return value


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
    )
    headers, rows, records = read_csv(output_path)
    if headers != [*EXPECTED_HEADERS, "来源页"] or len(rows) != 4:
        raise AssertionError(f"两页限制应输出四条数据：{headers!r}、{len(rows)} 行")
    if [row["商品"] for row in rows] != [row[0] for row in EXPECTED_ROWS[:4]]:
        raise AssertionError("两页限制输出了错误的商品或越过页数限制")
    if any("CN-005" in record for record in records):
        raise AssertionError("两页限制不应包含第三页数据")
    check_summary(output_path, pages=2, rows=4, stop_reason=STOP_AT_LIMIT_2)
    if STOP_AT_LIMIT_2 not in result.stdout:
        raise AssertionError("CLI 未报告达到两页限制")


def check_current_page(artifact_root: Path, base_url: str) -> None:
    output_path = artifact_root / "csv" / "current-page.csv"
    result = run_export(
        artifact_root=artifact_root,
        base_url=base_url,
        name="current-page",
        path="/page-1.html",
        max_pages=None,
        with_next=False,
    )
    headers, rows, _ = read_csv(output_path)
    if headers != [*EXPECTED_HEADERS, "来源页"] or len(rows) != 2:
        raise AssertionError("未提供下一页选择器时应仅导出当前页的两条数据")
    if [row[column] for row in rows for column in EXPECTED_HEADERS] != [
        value for row in EXPECTED_ROWS[:2] for value in row
    ]:
        raise AssertionError("仅导出当前页时输出了错误的数据")
    check_summary(output_path, pages=1, rows=2, stop_reason=STOP_CURRENT_PAGE)
    if STOP_CURRENT_PAGE not in result.stdout:
        raise AssertionError("CLI 未说明未提供下一页选择器，因此仅采集当前页")


def check_repeated_row_across_pages(artifact_root: Path, base_url: str) -> None:
    output_path = artifact_root / "csv" / "repeated-row-across-pages.csv"
    result = run_export(
        artifact_root=artifact_root,
        base_url=base_url,
        name="repeated-row-across-pages",
        path="/duplicate-1.html",
        max_pages=5,
        with_next=True,
    )
    headers, rows, _ = read_csv(output_path)
    if headers != [*EXPECTED_HEADERS, "来源页"] or len(rows) != 4:
        raise AssertionError("跨页重复行场景应保留两页各自的两条数据")
    repeated_rows = [row for row in rows if row["编号"] == "REP-001"]
    if len(repeated_rows) != 2:
        raise AssertionError("来自不同页面的相同数据行必须分别保留")
    if [row["来源页"] for row in repeated_rows] != [
        f"{base_url}/duplicate-1.html",
        f"{base_url}/duplicate-2.html",
    ]:
        raise AssertionError("重复数据行应分别保留各自的来源页")
    if [row["编号"] for row in rows] != ["REP-001", "REP-002", "REP-001", "REP-003"]:
        raise AssertionError("跨页重复行导出顺序或页面独有数据不正确")
    check_summary(output_path, pages=2, rows=4, stop_reason=STOP_AT_LAST_PAGE)
    if STOP_AT_LAST_PAGE not in result.stdout:
        raise AssertionError("跨页重复行场景未正常识别末页")


def check_missing_table_selector(artifact_root: Path, base_url: str) -> None:
    output_path = artifact_root / "csv" / "missing-table-selector.csv"
    result = run_export(
        artifact_root=artifact_root,
        base_url=base_url,
        name="missing-table-selector",
        path="/page-1.html",
        max_pages=None,
        with_next=False,
        table_selector="#missing-table",
        expected_returncode=2,
    )
    if "网页中没有找到可见的表格" not in result.stderr:
        raise AssertionError(f"缺失表格选择器未返回中文错误：\n{result.stderr}")
    if output_path.exists() or output_path.with_suffix(".summary.md").exists():
        raise AssertionError("表格选择器未匹配时不应生成 CSV 或采集摘要")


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
    check_summary(output_path, pages=1, rows=2, stop_reason=STOP_CURRENT_PAGE)


def write_manifest(artifact_root: Path) -> None:
    content = [
        "# 分页表格 CSV 烟测产物",
        "",
        "每个场景在 commands/ 中记录正式 CLI 命令和 stdin；stdout/ 与 stderr/ 保存完整输出。",
        "csv/ 中的文件由 CLI 直接生成；未更新场景保留了非零退出时的一行部分结果。",
        "screenshots/ 中的 PNG 来自真实 Chromium 加载并翻页后的页面。",
        "每个 CLI 场景使用独立的 Chromium 配置目录；命令结束后立即删除目录内容。",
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
    content.extend(["", "profiles/ 不保留 Chromium 配置文件。", ""])
    (artifact_root / "MANIFEST.md").write_text("\n".join(content), encoding="utf-8")


def main() -> int:
    artifact_root = _create_artifact_tree()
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
        check_current_page(artifact_root, base_url)
        check_repeated_row_across_pages(artifact_root, base_url)
        check_missing_table_selector(artifact_root, base_url)
        check_last_page(artifact_root, base_url)
        check_unchanged_page(artifact_root, base_url)
        check_legacy_single_page(artifact_root, base_url)
        write_manifest(artifact_root)
        print(
            "分页表格 CSV 烟测通过：完整三页、页数限制、仅当前页、跨页重复行、"
            "选择器错误、末页停止、未更新部分结果及旧式单页导出。"
        )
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
        failure_text = _redact_text(traceback.format_exc(), artifact_root)
        (artifact_root / "FAILURE.txt").write_text(failure_text, encoding="utf-8")
        print("烟测失败；已有审查产物保留在：<ARTIFACT_ROOT>", file=sys.stderr)
        print(failure_text, file=sys.stderr)
        return 1
    finally:
        server.shutdown()
        server.server_close()
        server_thread.join(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
