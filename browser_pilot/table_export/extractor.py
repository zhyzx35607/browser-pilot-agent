"""Discover and export conventional HTML tables from a live Playwright page."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from playwright.sync_api import Page
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError


def discover_tables(page: Page) -> list[dict[str, Any]]:
    """Return each rendered table's selector, headers, and up to five sample rows."""
    tables = page.locator("table")
    discovered: list[dict[str, Any]] = []
    for index in range(tables.count()):
        table = tables.nth(index)
        if table.is_visible():
            discovered.append(_table_preview(table, len(discovered) + 1))
    return discovered


def extract_table(
    page: Page,
    selector: str,
    *,
    next_selector: str | None = None,
    max_pages: int = 1,
    progress_callback: Callable[[int, int, str, int], None] | None = None,
) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """Extract table rows in page order and optionally follow a Next control.

    The callback receives the current page number, requested page limit, source
    URL, and number of non-empty rows extracted from that page.
    """
    if max_pages < 1:
        raise ValueError("max_pages must be at least 1")

    rows: list[dict[str, str]] = []
    rows_skipped = 0
    source_urls: list[str] = []
    headers: list[str] | None = None

    for page_number in range(1, max_pages + 1):
        table = page.locator(selector).first
        table.wait_for(state="attached")
        page_headers, page_rows, signature = _read_table(table)
        if headers is None:
            headers = page_headers
        if not headers:
            raise ValueError(f"Table at {page.url} has no columns to export")

        source_url = page.url
        source_urls.append(source_url)
        rows_on_page = 0
        for cells in page_rows:
            row = {
                field_name: cells[index] if index < len(cells) else ""
                for index, field_name in enumerate(headers)
            }
            if not any(value.strip() for value in row.values()):
                rows_skipped += 1
                continue
            rows.append(row)
            rows_on_page += 1

        if progress_callback is not None:
            progress_callback(page_number, max_pages, source_url, rows_on_page)

        if not next_selector or page_number >= max_pages:
            break
        next_button = page.locator(next_selector).first
        if (
            next_button.count() == 0
            or not next_button.is_visible()
            or not next_button.is_enabled()
            or next_button.get_attribute("aria-disabled") == "true"
        ):
            break

        previous_url = page.url
        next_button.click()
        if page.url == previous_url:
            try:
                page.wait_for_function(
                    """({selector, previous}) => {
                      const table = document.querySelector(selector);
                      return table && table.innerText !== previous;
                    }""",
                    arg={"selector": selector, "previous": signature},
                    timeout=5_000,
                )
            except PlaywrightTimeoutError:
                break

    return rows, {
        "pages_visited": len(source_urls),
        "rows_extracted": len(rows),
        "rows_skipped": rows_skipped,
        "source_urls": source_urls,
    }


def _table_preview(table: Any, index: int) -> dict[str, Any]:
    headers, rows, _ = _read_table(table)
    selector = table.evaluate(_unique_selector_script())
    return {
        "index": index,
        "selector": selector,
        "headers": headers,
        "rows": rows[:5],
    }


def _read_table(table: Any) -> tuple[list[str], list[list[str]], str]:
    data = table.evaluate(
        """table => {
          const rows = [...table.rows];
          const nonempty = row => [...row.cells].some(cell => cell.innerText.trim());
          const headerRow = table.querySelector('thead tr') || rows.find(row =>
            nonempty(row) && [...row.cells].every(cell => cell.tagName === 'TH')
          );
          const headers = headerRow ? [...headerRow.cells].map(cell => cell.innerText.trim()) : [];
          const bodyRows = [...table.querySelectorAll('tbody tr')].length
            ? [...table.querySelectorAll('tbody tr')]
            : rows.filter(row => !row.closest('thead') && !row.closest('tfoot') && row !== headerRow);
          const visibleRows = bodyRows.filter(row => row.getClientRects().length > 0);
          const columnCount = Math.max(
            headers.length,
            ...visibleRows.map(row => row.cells.length),
            0
          );
          const names = Array.from({length: columnCount}, (_, index) => headers[index] || `Column ${index + 1}`);
          const used = new Map();
          const uniqueNames = names.map(name => {
            const count = (used.get(name) || 0) + 1;
            used.set(name, count);
            return count === 1 ? name : `${name} (${count})`;
          });
          return {
            headers: uniqueNames,
            rows: visibleRows.map(row => [...row.cells].map(cell => cell.innerText.trim())),
            signature: table.innerText
          };
        }"""
    )
    return data["headers"], data["rows"], data["signature"]


def _unique_selector_script() -> str:
    return """element => {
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
