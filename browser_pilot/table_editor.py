"""Interactive terminal helpers for building table extraction recipes."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from playwright.sync_api import sync_playwright


def create_table_recipe(
    url: str,
    output: str | Path,
    *,
    output_format: str = "csv",
    headed: bool = True,
) -> Path:
    """Preview page tables and write a reusable table extraction recipe."""
    if output_format.lower() not in {"csv", "json", "both"}:
        raise ValueError("output_format must be 'csv', 'json', or 'both'")

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=not headed)
        page = browser.new_page()
        try:
            page.goto(url, wait_until="domcontentloaded")
            tables = page.locator("table").all()
            if not tables:
                raise ValueError(f"No HTML tables found at {page.url}")

            previews = [
                _table_preview(table, index)
                for index, table in enumerate(tables, start=1)
            ]
            for preview in previews:
                print(f"\nTable {preview['index']} ({preview['selector']})")
                print("Columns: " + " | ".join(preview["headers"]))
                for row in preview["rows"]:
                    print("  " + " | ".join(row))

            selected_table = _ask_index("Choose a table", len(tables))
            preview = previews[selected_table - 1]
            if not preview["headers"]:
                raise ValueError(f"Table {selected_table} has no columns to extract")
            selected_columns = _ask_columns(len(preview["headers"]))
            columns: dict[str, str] = {}
            for column_index in selected_columns:
                original_name = preview["headers"][column_index - 1]
                field_name = (
                    input(
                        f"Name for column {column_index} ({original_name}) [{original_name}]: "
                    ).strip()
                    or original_name
                )
                columns[field_name] = f"td:nth-child({column_index})"

            pagination: dict[str, Any] | None = None
            next_selector = input(
                "Next-page CSS selector (leave blank if there is no pagination): "
            ).strip()
            if next_selector:
                max_pages = input("Maximum pages to visit [10]: ").strip() or "10"
                pagination = {"next": next_selector, "max_pages": int(max_pages)}

            scroll_input = (
                input("Scroll to load additional rows? [Y/n]: ").strip().lower()
            )
            lazy_load = {
                "scroll": scroll_input not in {"n", "no"},
                "wait_ms": 200,
                "max_scrolls": 10,
            }
            table_selector = preview["selector"]
        finally:
            browser.close()

    extraction: dict[str, Any] = {
        "name": "table-data",
        "selector": table_selector,
        "row_selector": "tbody tr",
        "columns": columns,
        "lazy_load": lazy_load,
        "format": output_format.lower(),
    }
    if pagination:
        extraction["pagination"] = pagination

    recipe = {
        "name": Path(output).stem or "table-extraction",
        "steps": [
            {"navigate": {"url": url}},
            {"extract-table": extraction},
        ],
    }
    output_path = Path(output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        yaml.safe_dump(recipe, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    print(f"Saved recipe to {output_path}")
    return output_path


def _table_preview(table: Any, index: int) -> dict[str, Any]:
    header_cells = table.locator("thead tr").first.locator("th, td")
    has_header = header_cells.count() > 0
    if has_header:
        headers = [
            text.strip() or f"Column {column}"
            for column, text in enumerate(header_cells.all_inner_texts(), start=1)
        ]
    else:
        first_row = table.locator("tr").first.locator("th, td")
        headers = [f"Column {column}" for column in range(1, first_row.count() + 1)]

    rows = table.locator("tbody tr").all()
    if not rows:
        rows = table.locator("tr").all()
        if not has_header and rows:
            rows = rows[1:]

    row_preview = []
    for row in rows[:5]:
        row_preview.append(
            [cell.inner_text().strip() for cell in row.locator("th, td").all()]
        )

    selector = table.evaluate(
        """element => {
          if (element.id) return `table#${CSS.escape(element.id)}`;
          const classes = [...element.classList];
          if (classes.length) {
            const candidate = `table${classes.map(name => `.${CSS.escape(name)}`).join('')}`;
            if (document.querySelectorAll(candidate).length === 1) return candidate;
          }
          const parts = [];
          let node = element;
          while (node && node !== document.documentElement) {
            const tag = node.tagName.toLowerCase();
            const siblings = [...node.parentElement.children].filter(child => child.tagName === node.tagName);
            parts.unshift(`${tag}:nth-of-type(${siblings.indexOf(node) + 1})`);
            if (node.id) {
              parts[0] = `#${CSS.escape(node.id)}`;
              break;
            }
            node = node.parentElement;
          }
          return parts.join(' > ');
        }"""
    )
    return {
        "index": index,
        "selector": selector,
        "headers": headers,
        "rows": row_preview,
    }


def _ask_index(prompt: str, maximum: int) -> int:
    while True:
        answer = input(f"{prompt} [1-{maximum}]: ").strip()
        try:
            selected = int(answer)
        except ValueError:
            selected = 0
        if 1 <= selected <= maximum:
            return selected
        print(f"Enter a number from 1 to {maximum}.")


def _ask_columns(column_count: int) -> list[int]:
    default = ",".join(str(index) for index in range(1, column_count + 1))
    while True:
        answer = input(f"Columns to include, comma-separated [{default}]: ").strip()
        if not answer:
            return list(range(1, column_count + 1))
        try:
            selected = list(
                dict.fromkeys(int(value.strip()) for value in answer.split(","))
            )
        except ValueError:
            selected = []
        if selected and all(1 <= index <= column_count for index in selected):
            return selected
        print(f"Enter column numbers from 1 to {column_count}.")
