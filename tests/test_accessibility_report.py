from __future__ import annotations

import csv
import json
from pathlib import Path

from playwright.sync_api import sync_playwright

from browser_pilot.accessibility_review import check_page, write_accessibility_report


SOURCE_URL = "http://example.test/accessibility"


def _scan_page(page) -> list[dict[str, str]]:
    page.set_content(
        """<!doctype html>
        <html lang="zh-CN"><head><title>商品页面</title></head>
        <body>
          <main id="product-info" aria-label="产品信息">
            <section id="promotion" aria-label="促销信息">
              <img id="missing-alt" src="data:image/gif;base64,R0lGODlhAQABAAD/ACwAAAAAAQABAAACADs=" >
            </section>
          </main>
          <aside id="purchase-actions" aria-label="购买操作">
            <button id="unnamed-control"></button>
          </aside>
        </body></html>"""
    )
    return check_page(page)


def test_scan_findings_have_locatable_selectors_and_region_metadata() -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        findings = _scan_page(page)

        for issue, element_id in (
            ("missing-image-alt", "missing-alt"),
            ("unnamed-control", "unnamed-control"),
        ):
            finding = next(row for row in findings if row["issue"] == issue)
            assert element_id in finding["selector"]
            assert page.locator(finding["selector"]).count() == 1
            assert finding["region"]
            assert finding["region_label"]

        product_finding = next(row for row in findings if row["issue"] == "missing-image-alt")
        purchase_finding = next(row for row in findings if row["issue"] == "unnamed-control")
        assert product_finding["region"] == "#promotion"
        assert product_finding["region_label"] == "内容区（促销信息）"
        assert product_finding["region_label"] != purchase_finding["region_label"]

        browser.close()


def test_html_report_groups_by_region_and_filters_issue_types(tmp_path: Path) -> None:
    output = tmp_path / "accessibility.html"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        page_errors: list[str] = []
        page.on("pageerror", lambda error: page_errors.append(str(error)))
        findings = _scan_page(page)
        result = write_accessibility_report(output, findings, SOURCE_URL)

        page.set_content(result["html"].read_text(encoding="utf-8"))
        product_finding = next(row for row in findings if row["issue"] == "missing-image-alt")
        purchase_finding = next(row for row in findings if row["issue"] == "unnamed-control")
        product_region = page.get_by_role("region", name=product_finding["region_label"], exact=True)
        purchase_region = page.get_by_role("region", name=purchase_finding["region_label"], exact=True)
        assert product_region.count() == 1
        assert purchase_region.count() == 1
        assert "#missing-alt" in product_region.inner_text()
        assert "#unnamed-control" in purchase_region.inner_text()

        page.get_by_label("按问题类型筛选").select_option("missing-image-alt")
        visible_report = page.locator("body").inner_text()
        assert "#missing-alt" in visible_report
        assert "#unnamed-control" not in visible_report
        assert product_region.is_visible()
        assert purchase_region.is_hidden()
        assert page.locator("#empty-state").is_hidden()
        assert page.locator("#filter-count").inner_text() == f"显示 1 / {len(findings)} 项问题"

        page.locator("#issue-filter").evaluate(
            "select => {"
            "const option = document.createElement('option');"
            "option.value = 'unmatched-issue';"
            "option.textContent = '无匹配项';"
            "select.append(option);"
            "select.value = option.value;"
            "select.dispatchEvent(new Event('change'));"
            "}"
        )
        assert page.locator("#empty-state").is_visible()
        assert page.locator("#empty-state").inner_text() == "没有符合筛选条件的问题。"
        assert page.locator("#filter-count").inner_text() == f"显示 0 / {len(findings)} 项问题"
        assert product_region.is_hidden()
        assert purchase_region.is_hidden()
        assert not page_errors, page_errors

        browser.close()


def test_html_report_shows_empty_state_when_no_findings(tmp_path: Path) -> None:
    output = tmp_path / "empty-accessibility.html"
    result = write_accessibility_report(output, [], SOURCE_URL)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        page_errors: list[str] = []
        page.on("pageerror", lambda error: page_errors.append(str(error)))
        page.set_content(result["html"].read_text(encoding="utf-8"))

        assert page.locator("#empty-state").is_visible()
        assert page.locator("#empty-state").inner_text() == "没有发现这组常见问题。"
        assert page.locator("#filter-count").inner_text() == "显示 0 / 0 项问题"
        assert page.locator(".region-section").count() == 0
        assert not page_errors, page_errors

        browser.close()


def test_json_and_csv_keep_existing_issue_fields(tmp_path: Path) -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        findings = _scan_page(page)
        browser.close()

    json_path = tmp_path / "accessibility.json"
    csv_path = tmp_path / "accessibility.csv"
    write_accessibility_report(json_path, findings, SOURCE_URL)
    write_accessibility_report(csv_path, findings, SOURCE_URL)

    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["source_url"] == SOURCE_URL
    assert payload["total"] == len(findings)
    json_finding = next(row for row in payload["issues"] if row["issue"] == "missing-image-alt")
    assert json_finding["selector"] == "#missing-alt"
    assert {"severity", "issue", "label", "element", "selector", "detail", "help"} <= set(json_finding)

    with csv_path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        csv_rows = list(reader)
    assert {"severity", "issue", "label", "element", "selector", "detail", "help"} <= set(reader.fieldnames or ())
    csv_finding = next(row for row in csv_rows if row["issue"] == "missing-image-alt")
    assert csv_finding["selector"] == "#missing-alt"
