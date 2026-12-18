"""Preview the selected table before the table-export command collects it."""

from __future__ import annotations

from typing import Any

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page

from .extractor import preview_table as inspect_table
from .extractor import wait_for_table_ready


def preview_selected_table(page: Page, selector: str) -> dict[str, Any]:
    """Show a selected table's headers and sample rows before export."""
    try:
        # A page can finish navigation before a client-side framework inserts
        # the table.  Wait before checking the locator so delayed tables are
        # handled through the same bounded readiness path as extraction.
        wait_for_table_ready(page, selector)
        locator = page.locator(selector)
        if locator.count() == 0:
            raise ValueError(f"没有找到匹配的表格：{selector}")
        if locator.count() != 1:
            raise ValueError(f"表格选择器必须唯一匹配一个表格：{selector}")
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
        for index, row in enumerate(table["rows"][:5], start=1):
            print(f"示例行 {index}：" + " | ".join(row))
    else:
        print("示例行：（暂无数据行）")
    return table
