"""Run the interactive browser table export command."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

from .extractor import extract_table
from .preview import choose_table


def run_table_export(
    url: str,
    output: str | Path,
    *,
    next_selector: str | None = None,
    max_pages: int = 1,
    headed: bool = False,
) -> dict[str, Any]:
    """Preview a page's tables, export the selected table, and summarize sources."""
    output_path = Path(output).expanduser().resolve()
    if output_path.suffix.lower() != ".csv":
        raise ValueError("Table export output must end in .csv")
    if max_pages < 1:
        raise ValueError("--pages must be at least 1")
    if max_pages > 1 and not next_selector:
        raise ValueError("--next is required when --pages is greater than 1")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    visited_pages: list[tuple[str, int]] = []

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=not headed)
        page = browser.new_page()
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
                    f"Page {page_number}/{page_limit}: "
                    f"{rows_on_page} rows from {source_url}"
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
            browser.close()

    with output_path.open("w", encoding="utf-8", newline="") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=headers, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    summary_path = output_path.with_suffix(".summary.md")
    summary_lines = [
        "# Table export summary",
        "",
        f"Source page: {url}",
        f"{summary['pages_visited']} pages visited",
        f"{summary['rows_extracted']} rows exported",
        f"CSV: {output_path.name}",
        "",
        "Pages:",
    ]
    for index, (source_url, rows_on_page) in enumerate(visited_pages, start=1):
        summary_lines.append(f"{index}. {source_url} ({rows_on_page} rows)")
    summary_path.write_text("\n".join(summary_lines) + "\n", encoding="utf-8")

    return {
        "output": output_path,
        "summary": summary_path,
        "rows": summary["rows_extracted"],
        "pages": summary["pages_visited"],
    }
