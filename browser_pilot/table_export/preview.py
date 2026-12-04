"""Interactive table selection for the table-export command."""

from __future__ import annotations

from typing import Any

from playwright.sync_api import Page

from .extractor import discover_tables


def choose_table(page: Page) -> dict[str, Any]:
    """Print table previews and return the record selected by the user."""
    tables = discover_tables(page)
    if not tables:
        raise ValueError(f"No HTML tables found at {page.url}")

    for table in tables:
        caption = f" — {table['caption']}" if table["caption"] else ""
        print(f"\nTable {table['index']}{caption} ({table['selector']})")
        print("Headers: " + " | ".join(table["headers"]))
        for row in table["rows"]:
            print("  " + " | ".join(row))

    while True:
        answer = input(f"Choose a table [1-{len(tables)}]: ").strip()
        try:
            selected = int(answer)
        except ValueError:
            selected = 0
        if 1 <= selected <= len(tables):
            return tables[selected - 1]
        print(f"Enter a number from 1 to {len(tables)}.")
