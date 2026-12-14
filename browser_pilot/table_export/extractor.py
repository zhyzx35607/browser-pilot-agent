"""Export a selected HTML table from a live Playwright page."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from playwright.sync_api import Page
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError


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
        raise ValueError("--max-pages 必须至少为 1")

    rows: list[dict[str, str]] = []
    rows_skipped = 0
    source_urls: list[str] = []
    headers: list[str] | None = None
    source_field: str | None = None
    visited_pages: set[tuple[str, str]] = set()
    visited_grids: set[tuple[float, str]] = set()
    stop_reason = ""
    status = "partial"

    for page_number in range(1, max_pages + 1):
        try:
            tables = page.locator(selector)
            if tables.count() == 0:
                raise ValueError(f"网页中没有找到匹配的表格：{selector}")
            if tables.count() > 1:
                raise ValueError(f"表格选择器必须唯一匹配一个表格：{selector}")
            table = tables.first
            table.wait_for(state="attached")
            page_headers, page_rows, signature = _read_table(table)
            if headers is not None and page_headers != headers:
                raise ValueError(
                    f"第 {page_number} 页表头与第一页不一致："
                    f"第一页为 {headers!r}，当前页为 {page_headers!r}"
                )
            if not page_headers:
                raise ValueError(f"网页 {page.url} 中的表格没有可导出的列")
        except (PlaywrightError, ValueError) as exc:
            if not source_urls:
                raise
            stop_reason = f"翻页后表格读取失败，已保留已采集数据：{str(exc).splitlines()[0]}"
            break
        if headers is None:
            headers = page_headers
            if include_source:
                source_field = _source_field_name(headers)

        source_url = page.url
        page_signature = repr((page_headers, page_rows))
        page_identity = (source_url, page_signature)
        grid_identity = (signature["document"], page_signature)
        if page_identity in visited_pages or grid_identity in visited_grids:
            stop_reason = "下一页内容与已采集页面相同，已停止以避免重复采集"
            break
        visited_pages.add(page_identity)
        visited_grids.add(grid_identity)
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

        if not next_selector:
            status = "single_page"
            stop_reason = "未配置下一页选择器，仅采集当前页，未验证后续页"
            break

        clicked = False
        try:
            next_controls = page.locator(next_selector)
            if next_controls.count() > 1:
                raise ValueError(f"下一页选择器必须唯一匹配一个翻页控件：{next_selector}")
            next_button = next_controls.first
            if next_button.count() and next_button.is_visible():
                is_disabled = not next_button.is_enabled() or (
                    (next_button.get_attribute("aria-disabled") or "").casefold() == "true"
                )
                if is_disabled:
                    _validate_next_page_control(next_button, next_selector, for_click=False)
                    status = "complete"
                    stop_reason = "下一页按钮不可用，已到末页"
                    break
            if page_number >= max_pages:
                stop_reason = f"已达到最大页数限制（{max_pages} 页）"
                break
            if not next_button.count() or not next_button.is_visible():
                stop_reason = "未找到可见的下一页控件，无法确认已到末页"
                break

            _validate_next_page_control(next_button, next_selector)
            next_button.click(timeout=5_000)
            clicked = True
            page.wait_for_function(
                """async ({selector, previousText, previousDocument, stabilityMs}) => {
                  const table = document.querySelector(selector);
                  if (!table || !table.innerText.trim() ||
                      table.getAttribute('aria-busy') === 'true') return false;
                  const currentText = table.innerText;
                  const currentDocument = performance.timeOrigin;
                  if (currentText === previousText &&
                      currentDocument === previousDocument) return false;
                  await new Promise(resolve => setTimeout(resolve, stabilityMs));
                  const stableTable = document.querySelector(selector);
                  return !!stableTable && stableTable.innerText === currentText &&
                    performance.timeOrigin === currentDocument &&
                    stableTable.getAttribute('aria-busy') !== 'true';
                }""",
                arg={
                    "selector": selector,
                    "previousText": signature["text"],
                    "previousDocument": signature["document"],
                    "stabilityMs": 1_000,
                },
                timeout=5_000,
            )
        except PlaywrightTimeoutError:
            stop_reason = (
                "点击下一页后表格内容未变化或未稳定，已停止以避免重复采集"
                if clicked else "下一页点击超时，已保留已采集数据"
            )
            break
        except PlaywrightError as exc:
            stop_reason = f"翻页失败，已保留已采集数据：{str(exc).splitlines()[0]}"
            break

    if not stop_reason:
        stop_reason = "采集已停止"

    return rows, {
        "status": status,
        "pages_visited": len(source_urls),
        "rows_extracted": len(rows),
        "rows_skipped": rows_skipped,
        "source_urls": source_urls,
        "headers": [*headers, source_field] if source_field is not None else headers,
        "stop_reason": stop_reason,
    }


def _validate_next_page_control(
    control: Any, selector: str, *, for_click: bool = True
) -> None:
    """Reject unsafe click targets and selectors that do not identify pagination."""
    details = control.evaluate(
        """element => {
          const control = element.matches('a, button, input, [role="button"]')
            ? element
            : element.closest('a, button, input, [role="button"]');
          if (!control) return null;
          return {
            tag: control.tagName.toLowerCase(),
            type: (control.type || '').toLowerCase(),
            rel: (control.getAttribute('rel') || '').toLowerCase().split(/\\s+/),
            href: control.getAttribute('href'),
            labels: [
              control.getAttribute('aria-label'),
              control.getAttribute('title'),
              control.innerText,
              control.value
            ].filter(value => typeof value === 'string' && value.trim())
          };
        }"""
    )
    if details is None:
        raise ValueError(
            f"下一页选择器必须匹配明确的翻页链接或按钮：{selector}"
        )

    tag = details["tag"]
    control_type = details["type"]
    if for_click and (
        (tag == "button" and control_type != "button")
        or (tag == "input" and control_type != "button")
    ):
        raise ValueError(
            f"下一页选择器匹配了表单提交控件，已拒绝点击；"
            f"请改用非提交的翻页按钮：{selector}"
        )

    is_next_link = tag == "a" and "next" in details["rel"]
    labels = [re.sub(r"\s+", " ", label).strip().casefold() for label in details["labels"]]
    is_next_label = any(
        re.fullmatch(r"(?:下一页|后一页|后页)(?:\s*[›»>→])?", label)
        or re.fullmatch(r"next(?: page)?(?:\s*[›»>→])?", label)
        for label in labels
    )
    if not is_next_link and not is_next_label:
        raise ValueError(
            f"下一页选择器必须指向明确标注为“下一页”的链接或按钮，"
            f"或 rel=next 的链接：{selector}"
        )


def _source_field_name(headers: list[str]) -> str:
    """Keep a site's existing column named 来源页 intact."""
    field_name = "来源页"
    suffix = 2
    while field_name in headers:
        field_name = f"来源页 ({suffix})"
        suffix += 1
    return field_name


def _read_table(table: Any) -> tuple[list[str], list[list[str]], dict[str, Any]]:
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
          // Trim visual padding without removing intentional line breaks at the
          // start or end of a cell (for example, a leading <br>).
          const value = cell.getClientRects().length
            ? cell.innerText.replace(/^[\t\f\v ]+|[\t\f\v ]+$/g, '')
            : "";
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
        return parts.length ? parts.join(' / ') : `第 ${column + 1} 列`;
      });
      const usedNames = new Set();
      const uniqueHeaders = headers.map(name => {
        if (!usedNames.has(name)) {
          usedNames.add(name);
          return name;
        }
        let suffix = 2;
        let uniqueName = `${name} (${suffix})`;
        while (usedNames.has(uniqueName)) {
          suffix++;
          uniqueName = `${name} (${suffix})`;
        }
        usedNames.add(uniqueName);
        return uniqueName;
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
        signature: {text: table.innerText, document: performance.timeOrigin}
      };
    }"""
