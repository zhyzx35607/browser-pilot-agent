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
    visited_pages: set[str] = set()
    stop_reason = ""
    complete = True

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
            page_headers, page_rows, signature = _read_table(table)
        except (PlaywrightError, ValueError) as exc:
            raise ValueError(f"第 {page_number} 页采集失败：{exc}") from exc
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
            raise ValueError(
                f"第 {page_number} 页网页 {page.url} 中的表格没有可导出的列"
            )

        source_url = page.url
        # Compare the actual extracted grid rather than the URL: some sites leave
        # the URL untouched while paging, and others change it before rendering.
        page_signature = repr((page_headers, page_rows))
        if page_signature in visited_pages:
            stop_reason = "下一页内容与已采集页面相同，已停止以避免重复采集"
            complete = False
            break
        visited_pages.add(page_signature)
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
            stop_reason = "未配置下一页选择器，仅采集当前页"
            break
        try:
            next_controls = page.locator(next_selector)
            if next_controls.count() > 1:
                raise ValueError(
                    f"下一页选择器必须唯一匹配一个翻页控件：{next_selector}"
                )
            next_button = next_controls.first
            next_is_unavailable = (
                next_button.count() == 0
                or not next_button.is_visible()
                or not next_button.is_enabled()
                or (next_button.get_attribute("aria-disabled") or "").casefold()
                == "true"
            )
        except (PlaywrightError, ValueError) as exc:
            raise ValueError(
                f"第 {page_number} 页无法确认是否存在后续页面：{exc}"
            ) from exc
        if next_is_unavailable:
            stop_reason = "下一页按钮不可用，已到末页"
            break
        if page_number >= max_pages:
            stop_reason = f"已达到最大页数限制（{max_pages} 页），仍可能有后续页面"
            break

        try:
            _validate_next_page_control(next_button, next_selector)
            next_button.click()
        except (PlaywrightError, ValueError) as exc:
            raise ValueError(
                f"从第 {page_number} 页翻至第 {page_number + 1} 页失败：{exc}"
            ) from exc
        try:
            table_updated = _wait_for_table_update(
                page,
                selector,
                previous_text=signature,
                timeout_ms=5_000,
                stability_ms=1_000,
            )
        except (PlaywrightError, ValueError) as exc:
            raise ValueError(
                f"等待第 {page_number + 1} 页表格加载失败：{exc}"
            ) from exc
        if not table_updated:
            stop_reason = (
                f"点击下一页后第 {page_number + 1} 页表格内容未变化，"
                "已停止以避免重复采集"
            )
            complete = False
            break

    if not stop_reason:
        stop_reason = "采集已停止"

    return rows, {
        "pages_visited": len(source_urls),
        "rows_extracted": len(rows),
        "rows_skipped": rows_skipped,
        "source_urls": source_urls,
        "headers": [*headers, source_field] if source_field is not None else headers,
        "stop_reason": stop_reason,
        "complete": complete,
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
    timeout_ms: int,
    stability_ms: int,
) -> bool:
    deadline = time.monotonic() + timeout_ms / 1_000
    candidate_text: str | None = None
    stable_since = 0.0
    while time.monotonic() < deadline:
        remaining_ms = max(1, int((deadline - time.monotonic()) * 1_000))
        try:
            snapshot = page.locator(selector).first.evaluate(
                "table => ({text: table.innerText, visible: "
                "!table.hidden && table.getClientRects().length > 0 && "
                "getComputedStyle(table).display !== 'none' && "
                "getComputedStyle(table).visibility !== 'hidden'})",
                timeout=min(remaining_ms, 1_000),
            )
        except PlaywrightError:
            snapshot = None

        now = time.monotonic()
        current_text = (
            snapshot["text"]
            if snapshot and snapshot["visible"] and snapshot["text"].strip()
            else None
        )
        if current_text is None or current_text == previous_text:
            candidate_text = None
            stable_since = now
        elif current_text != candidate_text:
            candidate_text = current_text
            stable_since = now
        elif (now - stable_since) * 1_000 >= stability_ms:
            return True
        page.wait_for_timeout(min(100, remaining_ms))
    return False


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
    return data["headers"], data["rows"], data["signature"]


def _read_table_script() -> str:
    """Build a rectangular grid, repeating values covered by row/col spans."""
    return """table => {
      const allRows = [...table.rows];
      const matrix = [];
      const visible = [];
      const rowGroups = new Map();
      const isVisible = element => {
        const style = getComputedStyle(element);
        return !element.hidden &&
          element.getClientRects().length > 0 &&
          style.display !== 'none' &&
          style.visibility !== 'hidden';
      };
      allRows.forEach((row, index) => {
        const group = row.parentElement;
        if (!rowGroups.has(group)) rowGroups.set(group, []);
        rowGroups.get(group).push(index);
        visible[index] = isVisible(row);
      });

      allRows.forEach((row, rowIndex) => {
        matrix[rowIndex] ||= [];
        let columnIndex = 0;
        for (const cell of row.cells) {
          if (!isVisible(cell)) continue;
          while (matrix[rowIndex][columnIndex] !== undefined) columnIndex++;
          const columnSpan = Math.max(1, cell.colSpan);
          const groupRows = rowGroups.get(row.parentElement);
          const groupEnd = groupRows[groupRows.length - 1];
          const requestedRows = cell.rowSpan === 0 ? groupEnd - rowIndex + 1 : cell.rowSpan;
          const rowEnd = Math.min(groupEnd, rowIndex + Math.max(1, requestedRows) - 1);
          // Trim visual padding without removing intentional line breaks at the
          // start or end of a cell (for example, a leading <br>).
          const value = isVisible(cell)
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

      const headerRows = [...table.querySelectorAll('thead tr')].filter(isVisible);
      let headerIndexes;
      if (headerRows.length) {
        headerIndexes = headerRows.map(row => allRows.indexOf(row));
      } else {
        const firstVisibleRow = allRows.findIndex((row, index) => visible[index]);
        headerIndexes = [];
        for (let index = firstVisibleRow; index >= 0 && index < allRows.length; index++) {
          const row = allRows[index];
          const cells = [...row.cells].filter(isVisible);
          if (!visible[index] || !cells.length ||
              !cells.every(cell => cell.tagName === 'TH')) break;
          headerIndexes.push(index);
        }
      }
      const columnCount = Math.max(0, ...matrix.map((row, index) =>
        visible[index] ? row.length : 0
      ));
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
