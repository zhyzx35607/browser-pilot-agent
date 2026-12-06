"""Discover and export visible HTML tables from a live Playwright page."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from playwright.sync_api import Page
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError


def discover_tables(page: Page) -> list[dict[str, Any]]:
    """Return rendered tables with captions, headers, and up to five sample rows."""
    tables = page.locator("table")
    discovered: list[dict[str, Any]] = []
    for index in range(tables.count()):
        table = tables.nth(index)
        if table.is_visible():
            discovered.append(_table_preview(table, len(discovered) + 1))
    return discovered


def preview_table(page: Page, selector: str) -> dict[str, Any]:
    """Return a selected table's headers and up to five sample rows."""
    table = page.locator(selector).first
    table.wait_for(state="attached")
    data = table.evaluate(_read_table_script())
    return {
        "selector": selector,
        "caption": data["caption"],
        "headers": data["headers"],
        "rows": data["rows"][:5],
    }


def extract_table(
    page: Page,
    selector: str,
    *,
    next_selector: str | None = None,
    max_pages: int = 1,
    progress_callback: Callable[[int, int, str, int], None] | None = None,
    include_source: bool = False,
) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """Extract table rows and optionally follow a Next control.

    Set ``include_source`` to add each row's URL in a ``来源页`` column.
    """
    if max_pages < 1:
        raise ValueError("--max-pages must be at least 1")

    rows: list[dict[str, str]] = []
    rows_skipped = 0
    source_urls: list[str] = []
    headers: list[str] | None = None
    source_field: str | None = None
    visited_states: set[tuple[str, str]] = set()

    for page_number in range(1, max_pages + 1):
        table = page.locator(selector).first
        table.wait_for(state="attached")
        page_headers, page_rows, signature = _read_table(table)
        if headers is None:
            headers = page_headers
            if include_source:
                source_field = _source_field_name(headers)
        if not headers:
            raise ValueError(f"Table at {page.url} has no columns to export")

        source_url = page.url
        state = (source_url, signature)
        if state in visited_states:
            break
        visited_states.add(state)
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
            if source_field is not None:
                row[source_field] = source_url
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
        try:
            page.wait_for_function(
                """({selector, previousUrl, previousText}) => {
                  const table = document.querySelector(selector);
                  if (!table || !table.innerText.trim()) return false;
                  if (location.href !== previousUrl) {
                    return document.readyState !== 'loading';
                  }
                  return table.innerText !== previousText;
                }""",
                arg={
                    "selector": selector,
                    "previousUrl": previous_url,
                    "previousText": signature,
                },
                timeout=5_000,
            )
        except PlaywrightTimeoutError:
            break

    return rows, {
        "pages_visited": len(source_urls),
        "rows_extracted": len(rows),
        "rows_skipped": rows_skipped,
        "source_urls": source_urls,
        "headers": [*headers, source_field] if source_field is not None else headers,
    }


def _source_field_name(headers: list[str]) -> str:
    """Keep a site's existing column named 来源页 intact."""
    field_name = "来源页"
    suffix = 2
    while field_name in headers:
        field_name = f"来源页 ({suffix})"
        suffix += 1
    return field_name


def _table_preview(table: Any, index: int) -> dict[str, Any]:
    data = table.evaluate(_read_table_script())
    selector = table.evaluate(_unique_selector_script())
    return {
        "index": index,
        "selector": selector,
        "caption": data["caption"],
        "headers": data["headers"],
        "rows": data["rows"][:5],
    }


def _read_table(table: Any) -> tuple[list[str], list[list[str]], str]:
    data = table.evaluate(_read_table_script())
    return data["headers"], data["rows"], data["signature"]


def _read_table_script() -> str:
    """Build a rectangular grid, repeating values covered by row/col spans."""
    return """table => {
      const allRows = [...table.rows];
      const matrix = [];
      const visible = [];
      const rowGroups = new Map();
      allRows.forEach((row, index) => {
        const group = row.parentElement;
        if (!rowGroups.has(group)) rowGroups.set(group, []);
        rowGroups.get(group).push(index);
        visible[index] = row.getClientRects().length > 0;
      });

      allRows.forEach((row, rowIndex) => {
        matrix[rowIndex] ||= [];
        let columnIndex = 0;
        for (const cell of row.cells) {
          while (matrix[rowIndex][columnIndex] !== undefined) columnIndex++;
          const columnSpan = Math.max(1, cell.colSpan);
          const groupRows = rowGroups.get(row.parentElement);
          const groupEnd = groupRows[groupRows.length - 1];
          const requestedRows = cell.rowSpan === 0 ? groupEnd - rowIndex + 1 : cell.rowSpan;
          const rowEnd = Math.min(groupEnd, rowIndex + Math.max(1, requestedRows) - 1);
          const value = cell.getClientRects().length ? cell.innerText.trim() : "";
          let fits = false;
          while (!fits) {
            fits = true;
            for (let targetRow = rowIndex; targetRow <= rowEnd && fits; targetRow++) {
              for (
                let targetColumn = columnIndex;
                targetColumn < columnIndex + columnSpan;
                targetColumn++
              ) {
                if (matrix[targetRow]?.[targetColumn] !== undefined) {
                  fits = false;
                  break;
                }
              }
            }
            if (!fits) columnIndex++;
          }
          for (let targetRow = rowIndex; targetRow <= rowEnd; targetRow++) {
            matrix[targetRow] ||= [];
            for (let targetColumn = columnIndex; targetColumn < columnIndex + columnSpan; targetColumn++) {
              matrix[targetRow][targetColumn] = value;
            }
          }
          columnIndex += columnSpan;
        }
      });

      const headerRows = [...table.querySelectorAll('thead tr')];
      let headerIndexes;
      if (headerRows.length) {
        headerIndexes = headerRows.map(row => allRows.indexOf(row));
      } else {
        const firstVisibleRow = allRows.findIndex((row, index) => visible[index]);
        headerIndexes = [];
        for (let index = firstVisibleRow; index >= 0 && index < allRows.length; index++) {
          const row = allRows[index];
          if (!visible[index] || !row.cells.length ||
              ![...row.cells].every(cell => cell.tagName === 'TH')) break;
          headerIndexes.push(index);
        }
      }
      const columnCount = Math.max(0, ...matrix.map(row => row.length));
      const headers = Array.from({length: columnCount}, (_, column) => {
        const parts = [];
        for (const rowIndex of headerIndexes) {
          const label = (matrix[rowIndex]?.[column] || '').trim();
          if (label && parts[parts.length - 1] !== label) parts.push(label);
        }
        return parts.length ? parts.join(' / ') : `Column ${column + 1}`;
      });
      const usedNames = new Map();
      const uniqueHeaders = headers.map(name => {
        const count = (usedNames.get(name) || 0) + 1;
        usedNames.set(name, count);
        return count === 1 ? name : `${name} (${count})`;
      });
      const bodyIndexes = allRows.map((row, index) => index).filter(index => {
        const row = allRows[index];
        return visible[index] && !row.closest('thead') && !row.closest('tfoot') &&
          !headerIndexes.includes(index);
      });
      const rows = bodyIndexes.map(index => Array.from(
        {length: columnCount}, (_, column) => matrix[index]?.[column] || ''
      ));
      return {
        caption: table.caption?.innerText.trim() || '',
        headers: uniqueHeaders,
        rows,
        signature: table.innerText
      };
    }"""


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
