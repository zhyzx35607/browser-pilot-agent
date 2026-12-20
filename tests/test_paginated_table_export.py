import csv
from pathlib import Path

import pytest
import yaml
from playwright.sync_api import sync_playwright

from browser_pilot import load_recipe
from browser_pilot.cli import build_parser
from browser_pilot.runner import RecipeError
from browser_pilot.table_export.extractor import extract_table
from browser_pilot.table_export_reports import write_table_export


def test_write_table_export_round_trips_csv_special_cells(tmp_path: Path) -> None:
    headers = ["商品", "备注", "空值"]
    rows = [
        {
            "商品": "青瓷茶杯,限量",
            "备注": '第一行\n第二行，含有 "引号"。',
            "空值": "",
        }
    ]
    output = tmp_path / "orders.csv"

    csv_path, summary_path = write_table_export(
        output,
        rows,
        headers=headers,
        pages=[("https://example.test/orders?page=1", 1)],
        stop_reason="下一页按钮不可用，已到末页",
    )

    with csv_path.open(encoding="utf-8", newline="") as file:
        exported_rows = list(csv.DictReader(file))

    assert exported_rows == rows
    assert "实际采集页数：1" in summary_path.read_text(encoding="utf-8")
    assert "下一页按钮不可用，已到末页" in summary_path.read_text(encoding="utf-8")


def test_extract_table_preserves_page_order_and_source_column() -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_content(
                """<!doctype html><meta charset="utf-8">
                <table id="orders">
                  <thead><tr><th>名称</th><th>金额</th></tr></thead>
                  <tbody><tr><td>第 1 页</td><td>12</td></tr></tbody>
                </table>
                <button id="next" type="button" aria-label="下一页">下一页</button>
                <script>
                  const pages = [
                    ['第 1 页', '12'],
                    ['第 2 页', '34']
                  ];
                  let current = 0;
                  document.querySelector('#next').addEventListener('click', () => {
                    current += 1;
                    document.querySelector('tbody').innerHTML =
                      `<tr><td>${pages[current][0]}</td><td>${pages[current][1]}</td></tr>`;
                  });
                </script>"""
            )

            rows, summary = extract_table(
                page,
                "#orders",
                next_selector="#next",
                max_pages=2,
                include_source=True,
            )
        finally:
            browser.close()

    assert summary["headers"] == ["名称", "金额", "来源页"]
    assert rows == [
        {"名称": "第 1 页", "金额": "12", "来源页": "about:blank"},
        {"名称": "第 2 页", "金额": "34", "来源页": "about:blank"},
    ]
    assert summary["source_urls"] == ["about:blank", "about:blank"]
    assert summary["pages_visited"] == 2
    assert summary["stop_reason"] == "已达到最大页数限制（2 页）"
    assert summary["complete"] is False
    assert summary["truncated"] is True


def test_extract_table_stops_cleanly_when_next_control_is_disabled() -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_content(
                """<!doctype html><meta charset="utf-8">
                <table id="orders">
                  <thead><tr><th>名称</th></tr></thead>
                  <tbody><tr><td>唯一页面</td></tr></tbody>
                </table>
                <button id="next" type="button" aria-label="下一页" disabled>下一页</button>"""
            )

            rows, summary = extract_table(
                page, "#orders", next_selector="#next", max_pages=3
            )
        finally:
            browser.close()

    assert rows == [{"名称": "唯一页面"}]
    assert summary["pages_visited"] == 1
    assert summary["rows_extracted"] == 1
    assert summary["stop_reason"] == "下一页按钮不可用，已到末页"
    assert summary["complete"] is True


def test_extract_table_honors_max_pages_and_reports_truncation() -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_content(
                """<!doctype html><meta charset="utf-8">
                <table id="orders">
                  <thead><tr><th>名称</th></tr></thead>
                  <tbody><tr><td>第 1 页</td></tr></tbody>
                </table>
                <button id="next" type="button" aria-label="下一页">下一页</button>
                <script>
                  const pages = ['第 1 页', '第 2 页', '第 3 页'];
                  let current = 0;
                  document.querySelector('#next').addEventListener('click', () => {
                    current += 1;
                    document.querySelector('tbody').innerHTML =
                      `<tr><td>${pages[current]}</td></tr>`;
                  });
                </script>"""
            )

            rows, summary = extract_table(
                page, "#orders", next_selector="#next", max_pages=2
            )
        finally:
            browser.close()

    assert rows == [{"名称": "第 1 页"}, {"名称": "第 2 页"}]
    assert summary["pages_visited"] == 2
    assert summary["rows_extracted"] == 2
    assert summary["rows_skipped"] == 0
    assert summary["stop_reason"] == "已达到最大页数限制（2 页）"
    assert summary["complete"] is False
    assert summary["truncated"] is True


def test_table_export_cli_supports_pages_and_tables_alias() -> None:
    parser = build_parser()

    table_export_args = parser.parse_args(
        ["table-export", "https://example.test/orders", "--pages", "4"]
    )
    alias_args = parser.parse_args(
        ["tables", "https://example.test/orders", "--pages", "4"]
    )

    assert table_export_args.max_pages == 4
    assert alias_args.command == "tables"
    assert alias_args.pages == 4


def _recipe_with_pagination(pagination: object) -> dict[str, object]:
    return {
        "steps": [
            {
                "extract-table": {
                    "selector": "#orders",
                    "columns": {"name": ".name"},
                    "pagination": pagination,
                }
            }
        ]
    }


def test_load_recipe_accepts_extract_table_pagination_settings(tmp_path: Path) -> None:
    pagination = {
        "max_pages": 3,
        "wait_ms": 0,
        "next": "#next",
        "wait_for": ".loaded",
    }
    recipe_path = tmp_path / "paginated.yaml"
    recipe_path.write_text(
        yaml.safe_dump(_recipe_with_pagination(pagination), allow_unicode=True),
        encoding="utf-8",
    )

    recipe = load_recipe(recipe_path)

    assert recipe["steps"][0]["extract-table"]["pagination"] == pagination


@pytest.mark.parametrize(
    ("pagination", "message"),
    [
        ({"max_pages": 0}, "pagination.max_pages"),
        ({"wait_ms": -1}, "pagination.wait_ms"),
        ({"next": 123}, "pagination.next"),
        ({"wait_for": []}, "pagination.wait_for"),
        ([], "pagination"),
    ],
)
def test_load_recipe_rejects_invalid_extract_table_pagination(
    tmp_path: Path, pagination: object, message: str
) -> None:
    recipe_path = tmp_path / "invalid-pagination.yaml"
    recipe_path.write_text(
        yaml.safe_dump(_recipe_with_pagination(pagination), allow_unicode=True),
        encoding="utf-8",
    )

    with pytest.raises(RecipeError, match=message):
        load_recipe(recipe_path)
