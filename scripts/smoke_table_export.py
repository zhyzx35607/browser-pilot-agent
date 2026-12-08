#!/usr/bin/env python3
"""使用真实 Chromium 验证分页 HTML 表格预览、停止提示和 CSV 导出。"""

from __future__ import annotations

import csv
import functools
import http.server
import os
import subprocess
import tempfile
import threading
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
FIXTURE_ROOT = PROJECT_ROOT / "examples" / "table_export"
HEADERS = ["商品", "分类", "说明", "编号"]
ROWS = [
    ["青瓷茶杯", "厨房用品", "釉面细腻，适合日常使用。", "CN-001"],
    ["手工织巾", "家纺", '清洗前请先 "单独" 浸泡。', "CN-002"],
    ["春日花瓶", "家居", "瓶口较窄，适合放置\n单枝花。", "CN-003"],
    ["限定礼盒", "礼品, 节庆", '包装上印有 "春日限定" 字样。', "CN-004"],
    ["蓝釉餐盘", "厨房用品", "蓝白渐变，适合摆放甜点。", "CN-005"],
    ["旅行茶具", "户外", '收纳后仅 12 厘米，附赠 "便携袋"。', "CN-006"],
    ["手写卡片", "", "留空分类，供导出时检查空单元格。", "CN-007"],
]


class QuietRequestHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass


def run_export(url: str, output: Path, profile: Path, max_pages: int) -> str:
    environment = os.environ.copy()
    temporary_root = Path(environment.get("TMPDIR") or tempfile.gettempdir())
    environment["UV_PROJECT_ENVIRONMENT"] = str(temporary_root / "venv")
    result = subprocess.run(
        [
            "uv", "run", "--project", str(PROJECT_ROOT), "browser-pilot", "table-export",
            url,
            "--table-selector", "#orders",
            "--next-selector", "#next-page",
            "--max-pages", str(max_pages),
            "--out", str(output),
            "--profile", str(profile),
            "--headless",
        ],
        cwd=PROJECT_ROOT,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=environment,
        timeout=120,
    )
    if result.returncode:
        raise RuntimeError(
            "表格导出命令失败\n"
            f"标准输出：\n{result.stdout}\n标准错误：\n{result.stderr}"
        )
    if "表格预览：" not in result.stdout:
        raise AssertionError(f"命令没有先显示表格预览：\n{result.stdout}")
    for expected in ("表头：商品 | 分类 | 说明 | 编号", "示例行 1：青瓷茶杯", "示例行 2：手工织巾"):
        if expected not in result.stdout:
            raise AssertionError(f"预览缺少预期内容 {expected!r}\n{result.stdout}")
    if not output.is_file():
        raise AssertionError(f"命令未生成 CSV：{output}")
    return result.stdout


def read_csv(output: Path) -> list[list[str]]:
    with output.open(encoding="utf-8", newline="") as csv_file:
        reader = csv.reader(csv_file)
        if next(reader) != HEADERS:
            raise AssertionError("CSV 列名或列顺序不正确")
        return list(reader)


def assert_summary(output: Path, pages: int, rows: int, stop_text: str) -> str:
    summary = output.with_suffix(".summary.md").read_text(encoding="utf-8")
    expected = (f"实际采集页数：{pages}", f"采集行数：{rows}", "停止原因：", stop_text)
    for item in expected:
        if item not in summary:
            raise AssertionError(f"采集说明缺少 {item!r}：\n{summary}")
    return summary


def main() -> int:
    handler = functools.partial(QuietRequestHandler, directory=str(FIXTURE_ROOT))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/page-1.html"
        with tempfile.TemporaryDirectory(prefix="browser-pilot-tables-", dir=PROJECT_ROOT) as temp_dir:
            output_dir = Path(temp_dir)
            one_page = output_dir / "单页.csv"
            one_page_output = run_export(url, one_page, output_dir / "profile-one", 1)
            if "最大页数" not in one_page_output:
                raise AssertionError(f"只采一页时没有说明页数限制：\n{one_page_output}")
            if read_csv(one_page) != ROWS[:2]:
                raise AssertionError("只采一页时 CSV 没有只包含当前页的两条记录")
            assert_summary(one_page, 1, 2, "最大页数")

            complete = output_dir / "完整清单.csv"
            full_output = run_export(url, complete, output_dir / "profile-full", 10)
            rows = read_csv(complete)
            if rows != ROWS:
                raise AssertionError(f"分页 CSV 内容或行数不正确：{rows!r}")
            if len({row[3] for row in rows}) != len(ROWS):
                raise AssertionError("翻页过程重复导出了同一页记录")
            if "下一页" not in full_output and "末页" not in full_output:
                raise AssertionError(f"到达末页时没有提示下一页不可用：\n{full_output}")
            summary = assert_summary(complete, 3, len(ROWS), "下一页")
            if not all(f"page-{number}.html" in summary for number in (1, 2, 3)):
                raise AssertionError("采集说明没有列出全部来源网址")

            csv_text = complete.read_text(encoding="utf-8")
            if '"礼品, 节庆"' not in csv_text:
                raise AssertionError("含逗号的单元格没有按 CSV 规范加引号")
            if '""单独""' not in csv_text or '""春日限定""' not in csv_text:
                raise AssertionError("单元格中的双引号没有按 CSV 规范转义")
            if ROWS[2][2] not in rows[2][2] or "\n" not in rows[2][2]:
                raise AssertionError("单元格中的换行没有保留")
            if rows[-1][1] != "":
                raise AssertionError("空单元格没有保留为空字段")

            print("分页表格真实浏览器烟测通过：已验证预览、停止提示、三页采集和 CSV 特殊字符。")
            return 0
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
