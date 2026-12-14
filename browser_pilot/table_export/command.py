"""Run the selector-based, paginated table export command."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

from ..browser_session import open_browser_session, save_browser_session
from ..table_export_reports import write_table_export
from .extractor import extract_table
from .preview import preview_selected_table


def run_table_export(
    url: str,
    output: str | Path,
    *,
    selector: str,
    next_selector: str | None = None,
    max_pages: int = 1,
    headed: bool = False,
    profile: str | Path | None = None,
) -> dict[str, Any]:
    """Preview a selected table, collect its pages, then write CSV and report."""
    output_path = Path(output).expanduser().resolve()
    if output_path.suffix.lower() != ".csv":
        raise ValueError("输出路径必须使用 .csv 扩展名")
    if max_pages < 1:
        raise ValueError("--max-pages 必须至少为 1")
    if max_pages > 1 and not next_selector:
        raise ValueError("采集多页时必须提供 --next-selector")

    visited_pages: list[tuple[str, int]] = []
    with sync_playwright() as playwright:
        context = open_browser_session(playwright, headed=headed, profile=profile)
        page = context.new_page()
        try:
            page.goto(url, wait_until="domcontentloaded")
            preview_selected_table(page, selector)
            try:
                answer = input("按 Enter 确认导出，输入 n 取消：").strip().casefold()
            except EOFError as exc:
                raise ValueError("未收到导出确认，已取消") from exc
            if answer in {"n", "no", "否", "不"}:
                raise ValueError("已取消导出")

            def report_progress(
                page_number: int,
                page_limit: int,
                source_url: str,
                rows_on_page: int,
            ) -> None:
                visited_pages.append((source_url, rows_on_page))
                print(
                    f"正在采集第 {page_number}/{page_limit} 页："
                    f"{source_url}（{rows_on_page} 行）"
                )

            rows, summary = extract_table(
                page,
                selector,
                next_selector=next_selector,
                max_pages=max_pages,
                progress_callback=report_progress,
                include_source=True,
            )
        finally:
            try:
                save_browser_session(context, profile=profile)
            finally:
                context.close()

    # Write deliverables only after collection succeeds, so a navigation or
    # extraction failure cannot leave a partial CSV or collection note.
    stop_reason = summary["stop_reason"]
    output_path, summary_path = write_table_export(
        output_path,
        rows,
        headers=summary["headers"],
        pages=visited_pages,
        stop_reason=stop_reason,
    )

    return {
        "output": output_path,
        "summary": summary_path,
        "rows": summary["rows_extracted"],
        "pages": summary["pages_visited"],
        "source_urls": summary["source_urls"],
        "stop_reason": stop_reason,
    }


def run_table_export_from_cdp(
    cdp_url: str,
    output: str | Path,
    *,
    selector: str | None = None,
) -> dict[str, Any]:
    """Export the current page's loaded table without taking over its session."""
    output_path = Path(output).expanduser().resolve()
    if output_path.suffix.lower() != ".csv":
        raise ValueError("输出路径必须使用 .csv 扩展名")

    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(cdp_url, timeout=10_000)
        page = _current_page_with_tables(browser.contexts)
        if selector is None:
            selector = _choose_visible_table(page)

        preview_selected_table(page, selector)
        try:
            answer = input("按 Enter 确认导出，输入 n 取消：").strip().casefold()
        except EOFError as exc:
            raise ValueError("未收到导出确认，已取消") from exc
        if answer in {"n", "no", "否", "不"}:
            raise ValueError("已取消导出")

        rows, summary = extract_table(
            page,
            selector,
            max_pages=1,
            include_source=True,
        )
        source_url = page.url

    stop_reason = "只导出当前页面已加载的数据，未触发分页"
    output_path, summary_path = write_table_export(
        output_path,
        rows,
        headers=summary["headers"],
        pages=[(source_url, len(rows))],
        stop_reason=stop_reason,
    )
    return {
        "output": output_path,
        "summary": summary_path,
        "rows": summary["rows_extracted"],
        "pages": 1,
        "source_urls": [source_url],
        "stop_reason": stop_reason,
    }


def _current_page_with_tables(contexts: list[Any]) -> Any:
    candidates: list[tuple[Any, bool]] = []
    for context in contexts:
        for page in context.pages:
            if page.is_closed():
                continue
            details = page.evaluate(
                """() => ({
                  focused: document.hasFocus(),
                  hasVisibleTable: [...document.querySelectorAll('table')].some(table => {
                    const style = getComputedStyle(table);
                    return table.getClientRects().length > 0 &&
                      style.display !== 'none' && style.visibility !== 'hidden';
                  })
                })"""
            )
            if details["hasVisibleTable"]:
                candidates.append((page, details["focused"]))
    if not candidates:
        raise ValueError("当前 Chromium 页面没有可见的 HTML 表格")
    focused_pages = [page for page, focused in candidates if focused]
    return focused_pages[-1] if focused_pages else candidates[-1][0]


def _choose_visible_table(page: Any) -> str:
    tables = page.evaluate(
        """() => {
          const visible = [...document.querySelectorAll('table')].filter(table => {
            const style = getComputedStyle(table);
            return table.getClientRects().length > 0 &&
              style.display !== 'none' && style.visibility !== 'hidden';
          });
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
              const sameTag = [...element.parentElement?.children || []]
                .filter(sibling => sibling.localName === element.localName);
              if (sameTag.length > 1) part += `:nth-of-type(${sameTag.indexOf(element) + 1})`;
              parts.unshift(part);
              element = element.parentElement;
            }
            return parts.join(' > ');
          };
          return visible.map(table => ({
            selector: selectorFor(table),
            caption: table.caption?.innerText.trim() || '',
            headers: [...table.querySelectorAll('thead tr:last-child th')]
              .map(cell => cell.innerText.trim()).filter(Boolean),
            rows: [...table.querySelectorAll('tbody tr')].filter(row =>
              row.getClientRects().length > 0).length
          }));
        }"""
    )
    if not tables:
        raise ValueError("当前 Chromium 页面没有可见的 HTML 表格")
    print(f"当前页面：{page.url}")
    print("可见表格：")
    for index, table in enumerate(tables, start=1):
        caption = table["caption"] or "（无标题）"
        headers = " | ".join(table["headers"]) or "（未识别到表头）"
        print(
            f"  {index}. {caption}；{table['rows']} 行；"
            f"表头：{headers}"
        )
    try:
        answer = input("输入表格序号选择，输入 q 取消：").strip().casefold()
    except EOFError as exc:
        raise ValueError("未收到表格序号，已取消") from exc
    if answer in {"q", "n", "no", "否", "不"}:
        raise ValueError("已取消导出")
    try:
        index = int(answer)
    except ValueError as exc:
        raise ValueError("表格序号必须为数字") from exc
    if not 1 <= index <= len(tables):
        raise ValueError(f"表格序号必须在 1 到 {len(tables)} 之间")
    return tables[index - 1]["selector"]
