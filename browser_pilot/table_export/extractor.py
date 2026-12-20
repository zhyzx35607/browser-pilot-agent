"""Export a selected HTML table from a live Playwright page."""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from typing import Any

from playwright.sync_api import Page
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from .discovery import DEFAULT_DISCOVERY_TIMEOUT_MS, DEFAULT_SETTLE_MS


def wait_for_table_ready(
    page: Page,
    selector: str,
    *,
    timeout_ms: int = DEFAULT_DISCOVERY_TIMEOUT_MS,
    settle_ms: int = DEFAULT_SETTLE_MS,
) -> None:
    """Wait for a visible table to be attached and briefly DOM-stable.

    Frameworks frequently append table rows after ``DOMContentLoaded``.  A
    short stability window lets preview and extraction observe those rows while
    retaining a bounded wait for a selector that never appears.  If a visible
    table keeps changing, extraction proceeds with its latest snapshot once the
    timeout elapses.
    """
    if not selector.strip():
        raise ValueError("表格选择器不能为空")
    if timeout_ms < 1:
        raise ValueError("表格发现超时必须为正数")
    if settle_ms < 0:
        raise ValueError("表格稳定等待时间不能为负数")

    table = page.locator(selector).first
    try:
        table.wait_for(state="visible", timeout=timeout_ms)
    except PlaywrightTimeoutError as exc:
        raise ValueError(f"网页中没有找到可见的表格：{selector}") from exc

    deadline = time.monotonic() + timeout_ms / 1_000
    previous_markup: str | None = None
    stable_since = time.monotonic()
    while time.monotonic() < deadline:
        remaining_ms = max(1, int((deadline - time.monotonic()) * 1_000))
        try:
            snapshot = page.locator(selector).first.evaluate(
                "table => ({markup: table.outerHTML, visible: "
                "!table.hidden && table.getClientRects().length > 0 && "
                "getComputedStyle(table).display !== 'none' && "
                "getComputedStyle(table).visibility !== 'hidden'})",
                timeout=min(remaining_ms, 1_000),
            )
        except PlaywrightError:
            snapshot = None

        now = time.monotonic()
        markup = snapshot["markup"] if snapshot and snapshot["visible"] else None
        if markup is None:
            previous_markup = None
            stable_since = now
        elif markup != previous_markup:
            previous_markup = markup
            stable_since = now
        elif (now - stable_since) * 1_000 >= settle_ms:
            return
        page.wait_for_timeout(min(100, remaining_ms))

    # A live dashboard can keep changing markup indefinitely.  Use its latest
    # visible table rather than failing an otherwise valid export.


def preview_table(
    page: Page,
    selector: str,
    *,
    timeout_ms: int = DEFAULT_DISCOVERY_TIMEOUT_MS,
    settle_ms: int = DEFAULT_SETTLE_MS,
) -> dict[str, Any]:
    """Return a selected table's headers and up to five sample rows."""
    wait_for_table_ready(
        page,
        selector,
        timeout_ms=timeout_ms,
        settle_ms=settle_ms,
    )
    table = page.locator(selector).first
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
    timeout_ms: int = DEFAULT_DISCOVERY_TIMEOUT_MS,
    settle_ms: int = DEFAULT_SETTLE_MS,
    read_page: Callable[[Any], tuple[list[str], list[list[Any]], str]] | None = None,
    prepare_page: Callable[[Any], None] | None = None,
    after_next_page: Callable[[], None] | None = None,
    validate_next_control: bool = True,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Extract table rows and optionally follow a Next control.

    Set ``include_source`` to add each row's URL in a ``来源页`` column.
    """
    if max_pages < 1:
        raise ValueError("--max-pages 必须至少为 1")

    read_page = read_page or _read_table
    rows: list[dict[str, Any]] = []
    rows_seen = 0
    rows_skipped = 0
    source_urls: list[str] = []
    headers: list[str] | None = None
    source_field: str | None = None
    visited_pages: set[tuple[str, str]] = set()
    stop_reason = ""
    complete = True
    truncated = False

    for page_number in range(1, max_pages + 1):
        try:
            wait_for_table_ready(
                page,
                selector,
                timeout_ms=timeout_ms,
                settle_ms=settle_ms,
            )
            tables = page.locator(selector)
            table_count = tables.count()
            if table_count == 0:
                raise ValueError(f"网页中没有找到匹配的表格：{selector}")
            if table_count > 1:
                raise ValueError(f"表格选择器必须唯一匹配一个表格：{selector}")
            table = tables.first
            if prepare_page is not None:
                prepare_page(table)
            page_headers, page_rows, signature = read_page(table)
            if headers is None:
                headers = page_headers
                if include_source:
                    source_field = _source_field_name(headers)
            elif page_headers != headers:
                raise ValueError(
                    f"第 {page_number} 页表头与第一页不一致，已停止采集："
                    f"第一页为 {headers!r}，当前页为 {page_headers!r}"
                )
            if not headers:
                raise ValueError(f"网页 {page.url} 中的表格没有可导出的列")
            document_id = page.evaluate("() => performance.timeOrigin")
        except (PlaywrightError, ValueError) as exc:
            if not source_urls:
                raise
            stop_reason = f"第 {page_number} 页采集失败，已保留已采集数据：{exc}"
            complete = False
            break

        source_url = page.url
        page_signature = (source_url, signature)
        if page_signature in visited_pages:
            stop_reason = "下一页内容与已采集页面相同，已停止以避免重复采集"
            complete = False
            break
        visited_pages.add(page_signature)
        source_urls.append(source_url)
        rows_seen += len(page_rows)
        rows_on_page = 0
        for cells in page_rows:
            row = {
                field_name: cells[index] if index < len(cells) else ""
                for index, field_name in enumerate(headers)
            }
            if all(value is None or not str(value).strip() for value in row.values()):
                rows_skipped += 1
                continue
            if source_field is not None:
                row[source_field] = source_url
            rows.append(row)
            rows_on_page += 1

        if progress_callback is not None:
            progress_callback(page_number, max_pages, source_url, rows_on_page)

        if not next_selector:
            stop_reason = "未配置下一页选择器，仅采集当前页"
            break
        next_controls = page.locator(next_selector)
        if next_controls.count() > 1:
            raise ValueError(f"下一页选择器必须唯一匹配一个翻页控件：{next_selector}")
        next_button = next_controls.first
        if (
            next_button.count() == 0
            or not next_button.is_visible()
            or not next_button.is_enabled()
            or (next_button.get_attribute("aria-disabled") or "").casefold() == "true"
        ):
            stop_reason = "下一页按钮不可用，已到末页"
            break

        if page_number >= max_pages:
            stop_reason = f"已达到最大页数限制（{max_pages} 页）"
            complete = False
            truncated = True
            break
        if validate_next_control:
            _validate_next_page_control(next_button, next_selector)
        try:
            next_button.click()
            if after_next_page is not None:
                after_next_page()
            updated = _wait_for_table_update(
                page,
                selector,
                previous_text=signature,
                previous_url=source_url,
                previous_document=document_id,
                read_page=read_page,
                timeout_ms=timeout_ms,
                stability_ms=1_000,
            )
        except PlaywrightError as exc:
            stop_reason = f"翻页失败，已保留已采集数据：{exc}"
            complete = False
            break
        if not updated:
            stop_reason = "点击下一页后表格内容未变化，已停止以避免重复采集"
            complete = False
            break

    if not stop_reason:
        stop_reason = "采集已停止"

    return rows, {
        "pages_visited": len(source_urls),
        "rows_seen": rows_seen,
        "rows_extracted": len(rows),
        "rows_skipped": rows_skipped,
        "source_urls": source_urls,
        "headers": [*headers, source_field] if source_field is not None else headers,
        "stop_reason": stop_reason,
        "complete": complete,
        "truncated": truncated,
    }


def _validate_next_page_control(control: Any, selector: str) -> None:
    """Reject submit controls and selectors that do not identify pagination."""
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
              control.matches('input[type="button"]') ? control.value : ''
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
    if (tag == "button" and control_type != "button") or (
        tag == "input" and control_type != "button"
    ):
        raise ValueError(
            f"下一页选择器匹配了表单提交控件，已拒绝点击；"
            f"请改用非提交的翻页按钮：{selector}"
        )

    is_next_link = tag == "a" and "next" in details["rel"]
    labels = [
        re.sub(r"\s+", " ", label).strip().casefold()
        for label in details["labels"]
    ]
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


def _wait_for_table_update(
    page: Page,
    selector: str,
    *,
    previous_text: str,
    previous_url: str,
    previous_document: float,
    read_page: Callable[[Any], tuple[list[str], list[list[Any]], str]],
    timeout_ms: int,
    stability_ms: int,
) -> bool:
    deadline = time.monotonic() + timeout_ms / 1_000
    candidate: tuple[str, float, str] | None = None
    stable_since = 0.0
    while time.monotonic() < deadline:
        remaining_ms = max(1, int((deadline - time.monotonic()) * 1_000))
        try:
            table = page.locator(selector).first
            snapshot = table.evaluate(
                "table => ({documentId: performance.timeOrigin, visible: "
                "!table.hidden && table.getClientRects().length > 0 && "
                "getComputedStyle(table).display !== 'none' && "
                "getComputedStyle(table).visibility !== 'hidden'})",
                timeout=min(remaining_ms, 1_000),
            )
            signature = read_page(table)[2] if snapshot["visible"] else None
        except PlaywrightError:
            snapshot = None
            signature = None

        now = time.monotonic()
        current = (
            (page.url, snapshot["documentId"], signature)
            if snapshot and signature is not None
            else None
        )
        if current is None or current == (
            previous_url, previous_document, previous_text
        ):
            candidate = None
            stable_since = now
        elif current != candidate:
            candidate = current
            stable_since = now
        elif (now - stable_since) * 1_000 >= stability_ms and (
            current[1] != previous_document or current[2] != previous_text
        ):
            return True
        page.wait_for_timeout(min(100, remaining_ms))
    return candidate is not None and (time.monotonic() - stable_since) * 1_000 >= stability_ms


def _source_field_name(headers: list[str]) -> str:
    """Keep a site's existing column named 来源页 intact."""
    field_name = "来源页"
    suffix = 2
    while field_name in headers:
        field_name = f"来源页 ({suffix})"
        suffix += 1
    return field_name


def _read_table(table: Any) -> tuple[list[str], list[list[str]], str]:
    data = table.evaluate(_read_table_script())
    return data["headers"], data["rows"], repr((data["headers"], data["rows"]))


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
        signature: table.innerText
      };
    }"""
