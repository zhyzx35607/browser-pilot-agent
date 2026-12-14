"""Write the CSV and concise Chinese collection note for a table export."""

from __future__ import annotations

import csv
from collections.abc import Sequence
from pathlib import Path
from typing import Any


def write_table_export(
    output: str | Path,
    rows: Sequence[dict[str, str]],
    *,
    headers: Sequence[str],
    pages: Sequence[tuple[str, int]],
    stop_reason: str,
    status: str,
) -> tuple[Path, Path]:
    """Write a UTF-8 CSV and a Markdown note describing what was collected.

    ``pages`` contains each collected page URL and the number of data
    rows collected from it, in visit order. The CSV writer handles commas,
    quotes, embedded line breaks, Chinese text, and empty cells per RFC 4180.
    """
    csv_path = Path(output).expanduser().resolve()
    if csv_path.suffix.casefold() != ".csv":
        raise ValueError("输出路径必须使用 .csv 扩展名")
    if not headers:
        raise ValueError("CSV 至少需要一个列名")
    if not stop_reason.strip():
        raise ValueError("必须说明停止采集的原因")
    status_label = export_status_label(status)

    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(
            file,
            fieldnames=list(headers),
            lineterminator="\n",
        )
        writer.writeheader()
        writer.writerows(rows)

    summary_path = csv_path.with_suffix(".summary.md")
    summary = [
        "# 表格采集说明",
        "",
        f"采集状态：{status_label}",
        f"实际采集页数：{len(pages)}",
        f"采集行数：{len(rows)}",
        f"CSV 文件：{csv_path.name}",
        f"停止原因：{_one_line(stop_reason)}",
        "",
        "## 来源网址",
    ]
    if pages:
        summary.extend(
            f"{index}. `{_one_line(url)}`（{row_count} 行）"
            for index, (url, row_count) in enumerate(pages, start=1)
        )
    else:
        summary.append("未访问任何页面。")
    summary_path.write_text("\n".join(summary) + "\n", encoding="utf-8")
    return csv_path, summary_path


def _one_line(value: Any) -> str:
    """Keep user-visible metadata on one line and safe inside Markdown code."""
    return " ".join(str(value).replace("`", "\\`").split())


def export_status_label(status: str) -> str:
    """Describe completeness without treating a limit or failure as success."""
    return {
        "complete": "完整导出",
        "partial": "未完整导出（部分结果）",
        "single_page": "单页导出（未验证后续页）",
    }[status]
