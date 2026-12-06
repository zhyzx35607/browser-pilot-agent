"""Run the interactive browser table export command."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

from ..browser_session import open_browser_session, save_browser_session
from .extractor import extract_table
from .preview import choose_table


def run_table_export(
    url: str,
    output: str | Path,
    *,
    next_selector: str | None = None,
    max_pages: int = 1,
    headed: bool = False,
    profile: str | Path | None = None,
) -> dict[str, Any]:
    """Preview a page's tables, export the selected table, and list sources."""
    output_path = Path(output).expanduser().resolve()
    output_format = output_path.suffix.lower().lstrip(".")
    if output_format not in {"csv", "json"}:
        raise ValueError("输出路径必须使用 .csv 或 .json 扩展名")
    if max_pages < 1:
        raise ValueError("--max-pages 必须至少为 1")
    if max_pages > 1 and not next_selector:
        raise ValueError("--max-pages 大于 1 时必须提供 --next-selector")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    visited_pages: list[tuple[str, int]] = []

    with sync_playwright() as playwright:
        context = open_browser_session(playwright, headed=headed, profile=profile)
        page = context.new_page()
        try:
            page.goto(url, wait_until="domcontentloaded")
            selected = choose_table(page)

            def report_progress(
                page_number: int,
                page_limit: int,
                source_url: str,
                rows_on_page: int,
            ) -> None:
                visited_pages.append((source_url, rows_on_page))
                print(
                    f"正在采集第 {page_number}/{page_limit} 页："
                    f"{source_url}，{rows_on_page} 行"
                )

            rows, summary = extract_table(
                page,
                selected["selector"],
                next_selector=next_selector,
                max_pages=max_pages,
                progress_callback=report_progress,
            )
            headers = [str(header) for header in selected["headers"]]
        finally:
            try:
                save_browser_session(context, profile=profile)
            finally:
                context.close()

    if output_format == "csv":
        with output_path.open("w", encoding="utf-8", newline="") as csv_file:
            writer = csv.DictWriter(csv_file, fieldnames=headers, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    else:
        output_path.write_text(
            json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    summary_path = output_path.with_suffix(".summary.md")
    summary_lines = [
        "# 表格采集来源",
        "",
        f"实际采集页数：{summary['pages_visited']}",
        f"采集行数：{summary['rows_extracted']}",
        f"输出格式：{output_format.upper()}（{output_path.name}）",
        "",
        "来源页：",
    ]
    for index, (source_url, rows_on_page) in enumerate(visited_pages, start=1):
        summary_lines.append(f"{index}. {source_url}（{rows_on_page} 行）")
    summary_path.write_text("\n".join(summary_lines) + "\n", encoding="utf-8")

    return {
        "output": output_path,
        "summary": summary_path,
        "rows": summary["rows_extracted"],
        "pages": summary["pages_visited"],
        "source_urls": summary["source_urls"],
    }
