import csv
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from browser_pilot.cli import _print_table_export_result
from browser_pilot.table_export.extractor import extract_table
from browser_pilot.table_export_reports import write_table_export


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as playwright:
        instance = playwright.chromium.launch(headless=True)
        yield instance
        instance.close()


@pytest.fixture
def page(browser):
    instance = browser.new_page()
    yield instance
    instance.close()


def test_identical_rows_on_distinct_documents_and_csv_round_trip(page, tmp_path: Path):
    table = '''<meta charset="utf-8"><table id="orders">
      <tr><th>商品</th><th>说明</th><th>分类</th></tr>
      <tr><td>重复商品</td><td>逗号, "引号"<br>换行</td><td></td></tr>
      <tr><td>重复商品</td><td>逗号, "引号"<br>换行</td><td></td></tr></table>'''
    for number in (1, 2):
        control = (
            '<a id="next" rel="next" href="2.html">下一页</a>'
            if number == 1 else '<button id="next" disabled>下一页</button>'
        )
        (tmp_path / f"{number}.html").write_text(table + control, encoding="utf-8")
    page.goto((tmp_path / "1.html").as_uri())
    rows, summary = extract_table(page, "#orders", next_selector="#next", max_pages=2)

    expected = {"商品": "重复商品", "说明": '逗号, "引号"\n换行', "分类": ""}
    assert rows == [expected] * 4
    assert summary["status"] == "complete"
    assert summary["pages_visited"] == 2
    assert summary["rows_extracted"] == 4
    output, note = write_table_export(
        tmp_path / "重复.csv", rows, headers=summary["headers"],
        pages=[(url, 2) for url in summary["source_urls"]],
        stop_reason=summary["stop_reason"], status=summary["status"],
    )
    with output.open(encoding="utf-8", newline="") as handle:
        assert list(csv.reader(handle)) == [list(expected), *[list(expected.values())] * 4]
    assert "采集状态：完整导出" in note.read_text(encoding="utf-8")


def test_waits_for_actual_table_update_not_early_url_or_loading_row(page):
    page.set_content('''<table id="orders"><tr><th>商品</th></tr>
      <tbody id="data"><tr><td>第一页</td></tr></tbody></table>
      <button id="next" type="button">下一页</button>
      <script>
        document.querySelector('#next').onclick = () => {
          history.pushState({}, '', '#page-2');
          document.querySelector('#orders').setAttribute('aria-busy', 'true');
          document.querySelector('#data').innerHTML = '<tr><td>加载中</td></tr>';
          setTimeout(() => {
            document.querySelector('#data').innerHTML = '<tr><td>第二页完整数据</td></tr>';
            document.querySelector('#orders').removeAttribute('aria-busy');
            document.querySelector('#next').disabled = true;
          }, 1400);
        };
      </script>''')
    rows, summary = extract_table(page, "#orders", next_selector="#next", max_pages=3)
    assert rows == [{"商品": "第一页"}, {"商品": "第二页完整数据"}]
    assert summary["pages_visited"] == 2
    assert summary["status"] == "complete"


def test_disabled_non_pagination_control_is_not_treated_as_end_of_pages(page):
    page.set_content('''<table id="orders"><tr><th>商品</th></tr>
      <tr><td>已采集</td></tr></table>
      <button id="next" type="button" disabled>刷新</button>''')

    with pytest.raises(ValueError, match="明确标注为“下一页”"):
        extract_table(page, "#orders", next_selector="#next", max_pages=3)


@pytest.mark.parametrize(
    ("action", "reason"),
    [
        ("history.pushState({}, '', '#page-2')", "表格内容未变化或未稳定"),
        ("document.querySelector('th').innerText = '变更表头'", "表头与第一页不一致"),
    ],
)
def test_failed_pagination_preserves_partial_counts(page, action: str, reason: str):
    page.set_content(f'''<table id="orders"><tr><th>商品</th></tr>
      <tr><td>已采集</td></tr></table>
      <button id="next" type="button" onclick="{action}">下一页</button>''')
    rows, summary = extract_table(page, "#orders", next_selector="#next", max_pages=3)
    assert rows == [{"商品": "已采集"}]
    assert summary["status"] == "partial"
    assert summary["pages_visited"] == 1
    assert summary["rows_extracted"] == 1
    assert reason in summary["stop_reason"]


@pytest.mark.parametrize(
    ("status", "label", "exit_code"),
    [("complete", "完整导出", 0), ("partial", "未完整导出（部分结果）", 2),
     ("single_page", "单页导出（未验证后续页）", 0)],
)
def test_cli_reports_exact_status_counts_paths_and_reason(status, label, exit_code, capsys):
    result = {
        "status": status, "pages": 2, "rows": 4, "source_urls": ["https://example.test/1"],
        "output": Path("/tmp/结果.csv"), "summary": Path("/tmp/结果.summary.md"),
        "stop_reason": "测试停止原因",
    }
    assert _print_table_export_result(result) == exit_code
    assert capsys.readouterr().out.splitlines() == [
        f"{label}：共 2 页、4 行。", "来源网址：https://example.test/1",
        "CSV 文件：/tmp/结果.csv", "采集说明：/tmp/结果.summary.md", "停止原因：测试停止原因",
    ]
