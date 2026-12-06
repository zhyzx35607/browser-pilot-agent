#!/usr/bin/env python3
"""用真实 Chromium 验证三页表格预览与 CSV 导出。"""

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
EXPECTED_HEADERS = ["商品", "分类", "说明", "编号"]
EXPECTED_ROWS = [
    ["青瓷茶杯", "厨房用品", "釉面细腻，适合日常使用。", "CN-001"],
    ["手工织巾", "家纺", '清洗前请先 "单独" 浸泡。', "CN-002"],
    ["春日花瓶", "家居", "瓶口较窄，适合放置\n单枝花。", "CN-003"],
    ["限定礼盒", "礼品, 节庆", '包装上印有 "春日限定" 字样。', "CN-004"],
    ["蓝釉餐盘", "厨房用品", "蓝白渐变，适合摆放甜点。", "CN-005"],
    ["旅行茶具", "户外", '收纳后仅 12 厘米，附赠 "便携袋"。', "CN-006"],
]


class QuietRequestHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass


def main() -> int:
    handler = functools.partial(QuietRequestHandler, directory=str(FIXTURE_ROOT))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/page-1.html"
        with tempfile.TemporaryDirectory(
            prefix="browser-pilot-tables-", dir=PROJECT_ROOT
        ) as temp_dir:
            output_dir = Path(temp_dir)
            output_path = output_dir / "商品清单.csv"
            profile_path = output_dir / "profile"
            environment = os.environ.copy()
            environment["UV_PROJECT_ENVIRONMENT"] = str(
                Path(tempfile.gettempdir()) / "venv"
            )
            result = subprocess.run(
                [
                    "uv",
                    "run",
                    "--project",
                    str(PROJECT_ROOT),
                    "browser-pilot",
                    "tables",
                    url,
                    "--table-selector",
                    "#orders",
                    "--next-selector",
                    "#next-page",
                    "--pages",
                    "3",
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
                timeout=120,
            )
            if result.returncode:
                raise RuntimeError(
                    "表格导出命令失败\n"
                    f"标准输出：\n{result.stdout}\n标准错误：\n{result.stderr}"
                )

            preview_marker = "表格预览："
            confirmation_prompt = "按 Enter 确认导出"
            export_summary = "已采集 3 页、6 行"
            for expected in (
                preview_marker,
                "表头：商品 | 分类 | 说明 | 编号",
                "首行：青瓷茶杯",
                confirmation_prompt,
                export_summary,
            ):
                if expected not in result.stdout:
                    raise AssertionError(f"终端缺少预期内容 {expected!r}\n{result.stdout}")
            if not (
                result.stdout.index(preview_marker)
                < result.stdout.index(confirmation_prompt)
                < result.stdout.index(export_summary)
            ):
                raise AssertionError("导出确认提示没有出现在预览之后、采集结果之前")

            if not output_path.is_file() or output_path.stat().st_size == 0:
                raise AssertionError("命令未生成 CSV 文件")
            with output_path.open(encoding="utf-8", newline="") as csv_file:
                reader = csv.DictReader(csv_file)
                expected_headers = [*EXPECTED_HEADERS, "来源页"]
                if reader.fieldnames != expected_headers:
                    raise AssertionError(f"CSV 表头不正确：{reader.fieldnames!r}")
                rows = list(reader)

            if len(rows) != len(EXPECTED_ROWS):
                raise AssertionError(f"应采集 6 行，实际为 {len(rows)} 行")
            for index, (row, expected) in enumerate(zip(rows, EXPECTED_ROWS), start=1):
                actual = [row[header] for header in EXPECTED_HEADERS]
                if actual != expected:
                    raise AssertionError(
                        f"第 {index} 行内容不正确：预期 {expected!r}，实际 {actual!r}"
                    )
                expected_page = f"/page-{(index - 1) // 2 + 1}.html"
                if expected_page not in row["来源页"]:
                    raise AssertionError(
                        f"第 {index} 行来源页不正确：{row['来源页']!r}"
                    )

            csv_text = output_path.read_text(encoding="utf-8")
            if '"礼品, 节庆"' not in csv_text:
                raise AssertionError("含逗号的单元格没有按 CSV 规范加引号")
            if '""单独""' not in csv_text or '""春日限定""' not in csv_text:
                raise AssertionError("单元格中的双引号没有按 CSV 规范转义")
            summary_path = output_path.with_suffix(".summary.md")
            summary = summary_path.read_text(encoding="utf-8")
            if "实际采集页数：3" not in summary or "采集行数：6" not in summary:
                raise AssertionError("来源摘要没有记录实际采集页数和行数")
            if not all(f"page-{page}.html" in summary for page in (1, 2, 3)):
                raise AssertionError("来源摘要未列出全部三页")

            print("表格导出烟测通过：已验证三页预览、CSV 转义、换行内容与来源页。")
            return 0
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
