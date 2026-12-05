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
        raise ValueError("Table export output must end in .csv or .json")
    if max_pages < 1:
        raise ValueError("--max-pages must be at least 1")
    if max_pages > 1 and not next_selector:
        raise ValueError(
            "--next-selector is required when --max-pages is greater than 1"
        )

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
        "# Table export source manifest",
        "",
        f"{summary['pages_visited']} pages visited",
        f"{summary['rows_extracted']} rows exported",
        f"{output_format.upper()}: {output_path.name}",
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
        "source_urls": summary["source_urls"],
    }
