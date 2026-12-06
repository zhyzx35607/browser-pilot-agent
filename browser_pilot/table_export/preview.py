"""Interactive table selection for the table-export command."""

from __future__ import annotations

from typing import Any

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page

from .extractor import discover_tables, preview_table as inspect_table


def preview_selected_table(page: Page, selector: str) -> dict[str, Any]:
    """Show a selected table's headers and first row before export."""
    try:
        locator = page.locator(selector)
        if locator.count() == 0:
            raise ValueError(f"没有找到匹配的表格：{selector}")
        if locator.first.evaluate("element => element.tagName.toLowerCase()") != "table":
            raise ValueError("表格选择器必须匹配 HTML <table> 元素")
        table = inspect_table(page, selector)
    except PlaywrightError as exc:
        raise ValueError(f"无法预览表格选择器：{selector}") from exc
    caption = table["caption"]
    if caption:
        label = f"{caption}（{selector}）"
    else:
        label = selector
    print(f"\n表格预览：{label}")
    print("表头：" + " | ".join(table["headers"]))
    if table["rows"]:
        print("首行：" + " | ".join(table["rows"][0]))
    else:
        print("首行：（暂无数据行）")
    return table


def choose_table(page: Page) -> dict[str, Any]:
    """Print table previews and return the record selected by the user."""
    tables = discover_tables(page)
    if not tables:
        raise ValueError(f"网页中没有可见的 HTML 表格：{page.url}")

    for table in tables:
        caption = f"——{table['caption']}" if table["caption"] else ""
        print(f"\n表格 {table['index']}{caption}（{table['selector']}）")
        print("表头：" + " | ".join(table["headers"]))
        for row in table["rows"]:
            print("  示例行：" + " | ".join(row))

    while True:
        answer = input(f"请选择表格 [1-{len(tables)}]：").strip()
        try:
            selected = int(answer)
        except ValueError:
            selected = 0
        if 1 <= selected <= len(tables):
            return tables[selected - 1]
        print(f"请输入 1 到 {len(tables)} 之间的数字。")
