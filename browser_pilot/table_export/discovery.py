"""Discover visible HTML tables on a live Playwright page.

The table-export command accepts a CSS selector for compatibility with existing
workflows, but callers can also ask the page for its visible tables and choose
one by index.  Discovery waits briefly for client-side rendering to settle so a
page that inserts rows after ``DOMContentLoaded`` is represented accurately.
"""

from __future__ import annotations

from typing import Any

from playwright.sync_api import Page
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

# A page can finish navigation before a framework has inserted its table.  Keep
# this bounded so a page with no tables fails promptly while allowing ordinary
# delayed rendering to complete.
DEFAULT_DISCOVERY_TIMEOUT_MS = 5_000
DEFAULT_SETTLE_MS = 500

_VISIBLE_TABLES_SCRIPT = """() => {
  const visible = element => {
    const style = getComputedStyle(element);
    return !element.hidden &&
      element.getClientRects().length > 0 &&
      style.display !== 'none' &&
      style.visibility !== 'hidden';
  };
  return [...document.querySelectorAll('table')].filter(visible).length > 0;
}"""

_STABLE_VISIBLE_TABLES_SCRIPT = """async ({settleMs}) => {
  const visible = element => {
    const style = getComputedStyle(element);
    return !element.hidden &&
      element.getClientRects().length > 0 &&
      style.display !== 'none' &&
      style.visibility !== 'hidden';
  };
  const snapshot = () => [...document.querySelectorAll('table')]
    .filter(visible)
    .map(table => table.outerHTML)
    .join('\\u0000');
  if (!snapshot()) return false;
  const before = snapshot();
  await new Promise(resolve => setTimeout(resolve, settleMs));
  return snapshot() === before;
}"""


def wait_for_visible_tables(
    page: Page,
    *,
    timeout_ms: int = DEFAULT_DISCOVERY_TIMEOUT_MS,
    settle_ms: int = DEFAULT_SETTLE_MS,
) -> None:
    """Wait until at least one visible table exists and its markup settles.

    A timeout while waiting for stability is tolerated when a visible table is
    already present.  Some dashboards continuously update timestamps or row
    counters, and those pages still have a useful table to export.  A timeout
    while waiting for any visible table raises ``ValueError`` with a concise
    message for the command layer.
    """
    if timeout_ms < 1:
        raise ValueError("表格发现超时必须为正数")
    if settle_ms < 0:
        raise ValueError("表格稳定等待时间不能为负数")

    try:
        page.wait_for_function(
            _VISIBLE_TABLES_SCRIPT,
            timeout=timeout_ms,
        )
    except PlaywrightTimeoutError as exc:
        raise ValueError("当前页面没有可见的 HTML 表格") from exc

    try:
        page.wait_for_function(
            _STABLE_VISIBLE_TABLES_SCRIPT,
            arg={"settleMs": settle_ms},
            timeout=timeout_ms,
        )
    except PlaywrightTimeoutError:
        # A visible table was confirmed above.  Continue with its current
        # snapshot if the page keeps changing during the settle window.
        return


def list_visible_tables(
    page: Page,
    *,
    timeout_ms: int = DEFAULT_DISCOVERY_TIMEOUT_MS,
    settle_ms: int = DEFAULT_SETTLE_MS,
) -> list[dict[str, Any]]:
    """Return visible table metadata in document order.

    Each dictionary contains a unique CSS ``selector``, optional ``caption``,
    visible body ``rows`` count, grid-based ``column_count``, and the table's
    extracted ``headers``.  The generated selector is suitable for
    ``page.locator`` and remains scoped to the same table if sibling tables
    share a tag name.
    """
    wait_for_visible_tables(page, timeout_ms=timeout_ms, settle_ms=settle_ms)
    tables = page.evaluate(
        """() => {
          const visible = element => {
            const style = getComputedStyle(element);
            return !element.hidden &&
              element.getClientRects().length > 0 &&
              style.display !== 'none' &&
              style.visibility !== 'hidden';
          };
          const selectorFor = table => {
            if (table.id) {
              const idSelector = `#${CSS.escape(table.id)}`;
              if (document.querySelectorAll(idSelector).length === 1) return idSelector;
            }
            const parts = [];
            let element = table;
            while (element && element.nodeType === Node.ELEMENT_NODE) {
              let part = element.localName;
              if (element.id) {
                const idSelector = `#${CSS.escape(element.id)}`;
                if (document.querySelectorAll(idSelector).length === 1) {
                  parts.unshift(idSelector);
                  break;
                }
              }
              const parent = element.parentElement;
              const sameTag = parent
                ? [...parent.children].filter(sibling => sibling.localName === element.localName)
                : [];
              if (sameTag.length > 1) {
                part += `:nth-of-type(${sameTag.indexOf(element) + 1})`;
              }
              parts.unshift(part);
              element = parent;
            }
            return parts.join(' > ');
          };
          const headerRowsFor = table => {
            const rows = [...table.querySelectorAll('thead tr')].filter(visible);
            if (!rows.length) {
              const first = [...table.rows].find(row => {
                const cells = [...row.cells].filter(visible);
                return visible(row) && cells.length > 0 &&
                  cells.every(cell => cell.tagName === 'TH');
              });
              if (first) rows.push(first);
            }
            return rows;
          };
          const headerText = table => {
            return headerRowsFor(table)
              .flatMap(row => [...row.cells]
                .filter(visible)
                .map(cell => cell.innerText.trim()))
              .filter(Boolean);
          };
          const columnCount = table => {
            const rows = [...table.rows];
            const occupiedUntil = [];
            const rowGroupEnds = new Array(rows.length);
            let nextRowGroupEnd = rows.length;
            for (let rowIndex = rows.length - 1; rowIndex >= 0; rowIndex--) {
              if (rowIndex === rows.length - 1 ||
                  rows[rowIndex].parentElement !== rows[rowIndex + 1].parentElement) {
                nextRowGroupEnd = rowIndex + 1;
              }
              rowGroupEnds[rowIndex] = nextRowGroupEnd;
            }
            let width = 0;
            rows.forEach((row, rowIndex) => {
              let columnIndex = 0;
              const rowGroupEnd = rowGroupEnds[rowIndex];
              for (const cell of row.cells) {
                if (!visible(cell)) continue;
                const columnSpan = Math.max(1, cell.colSpan);
                while (true) {
                  while ((occupiedUntil[columnIndex] || 0) > rowIndex) {
                    columnIndex++;
                  }
                  let collision = -1;
                  for (let offset = 1; offset < columnSpan; offset++) {
                    if ((occupiedUntil[columnIndex + offset] || 0) > rowIndex) {
                      collision = offset;
                      break;
                    }
                  }
                  if (collision < 0) break;
                  columnIndex += collision + 1;
                }
                const spanEnd = cell.rowSpan === 0
                  ? rowGroupEnd
                  : Math.min(rowGroupEnd, rowIndex + cell.rowSpan);
                for (let offset = 0; offset < columnSpan; offset++) {
                  occupiedUntil[columnIndex + offset] = spanEnd;
                }
                columnIndex += columnSpan;
                if (visible(row)) width = Math.max(width, columnIndex);
              }
            });
            return width;
          };
          return [...document.querySelectorAll('table')]
            .filter(visible)
            .map((table, index) => ({
              index: index + 1,
              selector: selectorFor(table),
              caption: table.caption?.innerText.trim() || '',
              headers: headerText(table),
              column_count: columnCount(table),
              rows: [...table.querySelectorAll('tbody tr, tr')]
                .filter(row => visible(row) &&
                  !row.closest('thead') && !row.closest('tfoot') &&
                  !headerRowsFor(table).includes(row)).length
            }));
        }"""
    )
    if not tables:
        # This should only occur if the table disappeared after the wait.  Keep
        # the public error deterministic instead of returning an empty menu.
        raise ValueError("当前页面没有可见的 HTML 表格")
    return tables


def choose_visible_table(
    page: Page,
    index: int,
    *,
    timeout_ms: int = DEFAULT_DISCOVERY_TIMEOUT_MS,
    settle_ms: int = DEFAULT_SETTLE_MS,
) -> str:
    """Resolve a one-based visible table index to its unique CSS selector."""
    if index < 1:
        raise ValueError("表格序号无效：有效编号从 1 开始，请使用可见表格列表中的编号")
    tables = list_visible_tables(page, timeout_ms=timeout_ms, settle_ms=settle_ms)
    if index > len(tables):
        raise ValueError(
            f"表格序号无效：有效编号为 1 到 {len(tables)}，"
            "请使用可见表格列表中的编号"
        )
    return str(tables[index - 1]["selector"])
