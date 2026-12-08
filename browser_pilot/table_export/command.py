"""Run the selector-based, paginated table export command."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

from ..browser_session import open_browser_session, save_browser_session
from .extractor import extract_table
from .preview import preview_selected_table


def run_table_export(
    url: str,
    output: str | Path,
    *,
    selector: str,
    next_selector: str | None = None,
    max_pages: int = 1,
    headed: bool = False,
    profile: str | Path | None = None,
) -> dict[str, Any]:
    """Preview a selected table, collect its pages, then write CSV and report."""
    output_path = Path(output).expanduser().resolve()
    if output_path.suffix.lower() != ".csv":
        raise ValueError("输出路径必须使用 .csv 扩展名")
    if max_pages < 1:
        raise ValueError("--max-pages 必须至少为 1")
    if max_pages > 1 and not next_selector:
        raise ValueError("采集多页时必须提供 --next-selector")

    visited_pages: list[tuple[str, int]] = []
    with sync_playwright() as playwright:
        context = open_browser_session(playwright, headed=headed, profile=profile)
        page = context.new_page()
        try:
            page.goto(url, wait_until="domcontentloaded")
            preview_selected_table(page, selector)
            try:
                answer = input("按 Enter 确认导出，输入 n 取消：").strip().casefold()
            except EOFError as exc:
                raise ValueError("未收到导出确认，已取消") from exc
            if answer in {"n", "no", "否", "不"}:
                raise ValueError("已取消导出")

            def report_progress(
                page_number: int,
                page_limit: int,
                source_url: str,
                rows_on_page: int,
            ) -> None:
                visited_pages.append((source_url, rows_on_page))
                print(
                    f"正在采集第 {page_number}/{page_limit} 页："
                    f"{source_url}（{rows_on_page} 行）"
                )

            rows, summary = extract_table(
                page,
                selector,
                next_selector=next_selector,
                max_pages=max_pages,
                progress_callback=report_progress,
                include_source=True,
            )
        finally:
            try:
                save_browser_session(context, profile=profile)
            finally:
                context.close()

    # Write deliverables only after the browser has successfully collected all
    # rows, so a navigation or extraction failure cannot leave a partial CSV.
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="") as csv_file:
        writer = csv.DictWriter(
            csv_file,
            fieldnames=summary["headers"],
            lineterminator="\n",
        )
        writer.writeheader()
        writer.writerows(rows)

    summary_path = output_path.with_suffix(".summary.md")
    stop_reason = summary["stop_reason"]
    summary_lines = [
        "# 表格采集说明",
        "",
        f"实际采集页数：{summary['pages_visited']}",
        f"采集行数：{summary['rows_extracted']}",
        f"CSV 文件：{output_path.name}",
        f"停止原因：{stop_reason}",
        "",
        "## 来源网址",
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
        "stop_reason": stop_reason,
    }
