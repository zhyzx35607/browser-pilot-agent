import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

from browser_pilot.cli import build_parser, main
from browser_pilot.table_export import command as table_export_command
from browser_pilot.table_export.discovery import list_visible_tables
from browser_pilot.table_export.extractor import (
    _validate_next_page_control,
    extract_table,
)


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
    assert summary["complete"] is True


def test_table_export_ignores_hidden_tables_and_rows_at_every_dom_level() -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_content(
                """<!doctype html><meta charset="utf-8">
                <div hidden>
                  <table id="hidden-ancestor"><tr><td>祖先隐藏</td></tr></table>
                </div>
                <table id="hidden-display" style="display: none">
                  <tr><td>display 隐藏</td></tr>
                </table>
                <table id="hidden-visibility" style="visibility: hidden">
                  <tr><td>visibility 隐藏</td></tr>
                </table>
                <table id="hidden-attribute" hidden>
                  <tr><td>hidden 属性</td></tr>
                </table>
                <table id="visible">
                  <thead>
                    <tr><th>名称</th><th style="display: none" colspan="4">隐藏列</th></tr>
                    <tr style="visibility: hidden"><th colspan="4">隐藏表头</th></tr>
                  </thead>
                  <tbody hidden><tr><td>隐藏 tbody</td></tr></tbody>
                  <tbody style="display: none"><tr><td>隐藏 display</td></tr></tbody>
                  <tbody style="visibility: hidden"><tr><td>隐藏 visibility</td></tr></tbody>
                  <tbody>
                    <tr hidden><td>隐藏 tr 属性</td></tr>
                    <tr style="display: none"><td>隐藏 tr display</td></tr>
                    <tr style="visibility: hidden"><td>隐藏 tr visibility</td></tr>
                    <tr><td>可见记录</td><td style="display: none" colspan="4">隐藏数据</td></tr>
                  </tbody>
                </table>"""
            )

            tables = list_visible_tables(page, settle_ms=0)
            rows, summary = extract_table(page, "#visible", settle_ms=0)
        finally:
            browser.close()

    assert [table["selector"] for table in tables] == ["#visible"]
    assert tables[0]["rows"] == 1
    assert tables[0]["headers"] == ["名称"]
    assert tables[0]["column_count"] == 1
    assert rows == [{"名称": "可见记录"}]
    assert summary["rows_extracted"] == 1


def test_table_export_without_next_selector_uses_current_page_stop_reason() -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_content(
                """<!doctype html><meta charset="utf-8">
                <table id="orders">
                  <thead><tr><th>名称</th></tr></thead>
                  <tbody><tr><td>当前页记录</td></tr></tbody>
                </table>"""
            )
            rows, summary = extract_table(page, "#orders", max_pages=1)
        finally:
            browser.close()

    assert rows == [{"名称": "当前页记录"}]
    assert summary["pages_visited"] == 1
    assert summary["stop_reason"] == "未配置下一页选择器，仅采集当前页"
    assert summary["complete"] is True


def test_table_export_follows_next_page_until_disabled_without_repeating_rows() -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_content(
                """<!doctype html><meta charset="utf-8">
                <table id="orders">
                  <thead><tr><th>名称</th><th>备注</th></tr></thead>
                  <tbody><tr><td>第 1 页</td><td>首批</td></tr></tbody>
                </table>
                <button id="next" type="button" aria-label="下一页">下一页</button>
                <script>
                  const pages = [
                    [['第 1 页', '首批']],
                    [['第 2 页', '含有 "引号"']],
                    [['第 3 页', '第三页']]
                  ];
                  let current = 0;
                  const button = document.querySelector('#next');
                  button.addEventListener('click', () => {
                    if (current >= pages.length - 1) return;
                    current += 1;
                    document.querySelector('tbody').innerHTML = pages[current]
                      .map(row => `<tr>${row.map(cell => `<td>${cell}</td>`).join('')}</tr>`)
                      .join('');
                    if (current === pages.length - 1) {
                      button.disabled = true;
                      button.setAttribute('aria-disabled', 'true');
                    }
                  });
                </script>"""
            )

            first_page_rows, first_page_summary = extract_table(
                page, "#orders", next_selector="#next", max_pages=1
            )
            assert [row["名称"] for row in first_page_rows] == ["第 1 页"]
            assert first_page_summary["pages_visited"] == 1
            assert "最大页数限制" in first_page_summary["stop_reason"]
            assert "仍可能有后续页面" in first_page_summary["stop_reason"]
            assert first_page_summary["complete"] is True

            rows, summary = extract_table(
                page, "#orders", next_selector="#next", max_pages=5
            )
        finally:
            browser.close()

    assert [row["名称"] for row in rows] == ["第 1 页", "第 2 页", "第 3 页"]
    assert rows[1]["备注"] == '含有 "引号"'
    assert summary["pages_visited"] == 3
    assert summary["rows_extracted"] == 3
    assert "下一页按钮不可用" in summary["stop_reason"]
    assert summary["complete"] is True


def test_table_export_preserves_rows_shared_by_different_pages() -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_content(
                """<!doctype html><meta charset="utf-8">
                <table id="orders">
                  <thead><tr><th>名称</th></tr></thead>
                  <tbody><tr><td>共享记录</td></tr><tr><td>第一页独有</td></tr></tbody>
                </table>
                <button id="next" type="button" aria-label="下一页">下一页</button>
                <script>
                  document.querySelector('#next').addEventListener('click', () => {
                    document.querySelector('tbody').innerHTML =
                      '<tr><td>共享记录</td></tr><tr><td>第二页独有</td></tr>';
                    document.querySelector('#next').disabled = true;
                  });
                </script>"""
            )

            rows, summary = extract_table(
                page, "#orders", next_selector="#next", max_pages=3
            )
        finally:
            browser.close()

    assert [row["名称"] for row in rows] == [
        "共享记录",
        "第一页独有",
        "共享记录",
        "第二页独有",
    ]
    assert summary["pages_visited"] == 2
    assert summary["rows_extracted"] == 4
    assert summary["complete"] is True


def test_table_export_cli_exports_current_page_without_next_selector(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    html_path = tmp_path / "orders.html"
    html_path.write_text(
        """<!doctype html><meta charset="utf-8">
        <table id="orders">
          <thead><tr><th>名称</th></tr></thead>
          <tbody><tr><td>当前页记录</td></tr></tbody>
        </table>""",
        encoding="utf-8",
    )
    output_path = tmp_path / "orders.csv"

    def open_test_browser_session(playwright, *, headed=False, profile=None):
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context()
        close_context = context.close

        def close_context_and_browser():
            try:
                close_context()
            finally:
                browser.close()

        context.close = close_context_and_browser
        return context

    monkeypatch.setattr(
        table_export_command, "open_browser_session", open_test_browser_session
    )
    monkeypatch.setattr(
        table_export_command, "save_browser_session", lambda context, *, profile=None: None
    )
    monkeypatch.setattr("builtins.input", lambda prompt: "")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "browser-pilot",
            "table-export",
            html_path.as_uri(),
            "--table-selector",
            "#orders",
            "--out",
            str(output_path),
        ],
    )

    assert main() == 0

    assert output_path.read_text(encoding="utf-8").splitlines() == [
        "名称,来源页",
        f"当前页记录,{html_path.as_uri()}",
    ]
    assert "停止原因：未配置下一页选择器，仅采集当前页" in capsys.readouterr().out


def test_table_export_marks_unchanged_page_incomplete_and_preserves_rows() -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_content(
                """<!doctype html><meta charset="utf-8">
                <table id="orders">
                  <thead><tr><th>名称</th><th>备注</th></tr></thead>
                  <tbody><tr><td>第 1 页</td><td>首批</td></tr></tbody>
                </table>
                <button id="next" type="button" aria-label="下一页">下一页</button>"""
            )

            rows, summary = extract_table(
                page, "#orders", next_selector="#next", max_pages=3
            )
        finally:
            browser.close()

    assert rows == [{"名称": "第 1 页", "备注": "首批"}]
    assert summary["pages_visited"] == 1
    assert summary["rows_extracted"] == 1
    assert summary["complete"] is False


def test_table_export_marks_repeated_page_incomplete_and_preserves_unique_rows() -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_content(
                """<!doctype html><meta charset="utf-8">
                <table id="orders">
                  <thead><tr><th>名称</th><th>备注</th></tr></thead>
                  <tbody><tr><td>第 1 页</td><td>首批</td></tr></tbody>
                </table>
                <button id="next" type="button" aria-label="下一页">下一页</button>
                <script>
                  const pages = [
                    [['第 1 页', '首批']],
                    [['第 2 页', '第二批']],
                    [['第 1 页', '首批']]
                  ];
                  let current = 0;
                  document.querySelector('#next').addEventListener('click', () => {
                    current += 1;
                    document.querySelector('tbody').innerHTML = pages[current]
                      .map(row => `<tr>${row.map(cell => `<td>${cell}</td>`).join('')}</tr>`)
                      .join('');
                  });
                </script>"""
            )

            rows, summary = extract_table(
                page, "#orders", next_selector="#next", max_pages=5
            )
        finally:
            browser.close()

    assert rows == [
        {"名称": "第 1 页", "备注": "首批"},
        {"名称": "第 2 页", "备注": "第二批"},
    ]
    assert summary["pages_visited"] == 2
    assert summary["rows_extracted"] == 2
    assert summary["complete"] is False


def test_table_export_makes_colliding_duplicate_headers_unique() -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_content(
                """<!doctype html><meta charset="utf-8">
                <table id="orders">
                  <thead><tr><th>名称</th><th>名称</th><th>名称 (2)</th></tr></thead>
                  <tbody><tr><td>甲</td><td>乙</td><td>丙</td></tr></tbody>
                </table>"""
            )
            rows, summary = extract_table(page, "#orders")
        finally:
            browser.close()

    headers = summary["headers"]
    assert headers == ["名称", "名称 (2)", "名称 (2) (2)"]
    assert len(headers) == len(set(headers))
    assert rows == [{headers[0]: "甲", headers[1]: "乙", headers[2]: "丙"}]


def test_table_export_expands_rowspan_and_colspan_and_reports_column_count() -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_content(
                """<!doctype html><meta charset="utf-8">
                <table id="inventory">
                  <thead>
                    <tr><th rowspan="2">仓库</th><th colspan="2">商品库存</th>
                      <th rowspan="2">备注</th></tr>
                    <tr><th>商品</th><th>数量</th></tr>
                  </thead>
                  <tbody>
                    <tr><td rowspan="2">北仓</td><td>青瓷茶杯</td><td>12</td>
                      <td>完整</td></tr>
                    <tr><td colspan="2">亚麻毛巾（缺货）</td><td>待补货</td></tr>
                  </tbody>
                </table>"""
            )

            tables = list_visible_tables(page)
            rows, summary = extract_table(page, "#inventory")
        finally:
            browser.close()

    assert summary["headers"] == [
        "仓库",
        "商品库存 / 商品",
        "商品库存 / 数量",
        "备注",
    ]
    assert rows == [
        {
            "仓库": "北仓",
            "商品库存 / 商品": "青瓷茶杯",
            "商品库存 / 数量": "12",
            "备注": "完整",
        },
        {
            "仓库": "北仓",
            "商品库存 / 商品": "亚麻毛巾（缺货）",
            "商品库存 / 数量": "亚麻毛巾（缺货）",
            "备注": "待补货",
        },
    ]
    assert tables[0]["column_count"] == 4


def test_table_export_table_menu_shows_dimensions_and_rejects_out_of_range_index(
    monkeypatch, capsys
) -> None:
    class Page:
        url = "https://example.test/orders"

    monkeypatch.setattr(
        table_export_command,
        "list_visible_tables",
        lambda page: [
            {
                "caption": "订单",
                "headers": ["编号", "金额"],
                "rows": 3,
                "column_count": 2,
                "selector": "#orders",
            }
        ],
    )

    for index in (0, 2):
        try:
            table_export_command._choose_visible_table(Page(), table_index=index)
        except ValueError as exc:
            assert str(exc) == (
                "表格序号无效：请输入上方可见表格列表中的有效编号（1 到 1）"
            )
        else:
            raise AssertionError("invalid table index should be rejected")

    output = capsys.readouterr().out
    assert "3 行、2 列" in output
    assert "表头：编号 | 金额" in output


def test_table_export_does_not_read_password_value_when_rejecting_form_control() -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_content(
                '<input id="password" type="password" value="不可读取的凭据">'
            )
            page.evaluate(
                """() => {
                  const input = document.querySelector('#password');
                  Object.defineProperty(input, 'value', {
                    get() {
                      window.passwordValueReads = (window.passwordValueReads || 0) + 1;
                      return '不可读取的凭据';
                    }
                  });
                }"""
            )

            try:
                _validate_next_page_control(page.locator("#password"), "#password")
            except ValueError as exc:
                assert "表单提交控件，已拒绝点击" in str(exc)
            else:
                raise AssertionError("password inputs should not be accepted as pagination")

            value_reads = page.evaluate("window.passwordValueReads || 0")
        finally:
            browser.close()

    assert value_reads == 0
