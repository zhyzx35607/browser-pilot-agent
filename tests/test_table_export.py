from playwright.sync_api import sync_playwright

from browser_pilot.cli import build_parser
from browser_pilot.table_export.extractor import extract_table


def test_table_export_arguments_cover_url_selectors_and_page_limit() -> None:
    args = build_parser().parse_args(
        [
            "table-export",
            "https://example.test/orders",
            "--table-selector",
            "#orders",
            "--next-selector",
            "#next-page",
            "--max-pages",
            "3",
        ]
    )

    assert args.command == "table-export"
    assert args.url == "https://example.test/orders"
    assert args.table_selector == "#orders"
    assert args.next_selector == "#next-page"
    assert args.max_pages == 3


def test_table_export_parses_cells_from_a_real_browser_page() -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_content(
                """<!doctype html><meta charset="utf-8">
                <table id="orders">
                  <thead><tr><th>商品</th><th>分类</th><th>说明</th></tr></thead>
                  <tbody>
                    <tr><td>青瓷茶杯</td><td></td>
                      <td>第一行<br>第二行，含有 "引号"。</td></tr>
                  </tbody>
                </table>"""
            )
            rows, summary = extract_table(page, "#orders", include_source=True)
        finally:
            browser.close()

    assert summary["headers"] == ["商品", "分类", "说明", "来源页"]
    assert rows == [
        {
            "商品": "青瓷茶杯",
            "分类": "",
            "说明": '第一行\n第二行，含有 "引号"。',
            "来源页": "about:blank",
        }
    ]
    assert summary["pages_visited"] == 1
