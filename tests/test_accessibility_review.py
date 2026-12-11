from __future__ import annotations

import json
from pathlib import Path

from playwright.sync_api import sync_playwright

from browser_pilot.accessibility_review import check_page, write_accessibility_report


def test_accessibility_review_locates_common_issues_and_exports_json(
    tmp_path: Path,
) -> None:
    source_url = "http://example.test/accessibility"
    output = tmp_path / "accessibility.json"

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        page.set_content(
            """<!doctype html>
            <html lang="zh-CN"><head><title>示例</title></head>
            <body><main>
              <img id="missing-alt" src="data:image/gif;base64,R0lGODlhAQABAAD/ACwAAAAAAQABAAACADs=">
              <button id="unnamed-control"></button>
              <p id="low-contrast" style="color:#aaa;background:#fff">浅色文字</p>
            </main></body></html>"""
        )
        rows = check_page(page)
        for issue_id, element_id in (
            ("missing-image-alt", "missing-alt"),
            ("unnamed-control", "unnamed-control"),
            ("low-contrast", "low-contrast"),
        ):
            match = next(row for row in rows if row["issue"] == issue_id)
            assert element_id in match["selector"]
            assert page.locator(match["selector"]).count() > 0
        browser.close()

    write_accessibility_report(output, rows, source_url)
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["source_url"] == source_url
    assert report["total"] == len(rows)
    assert {row["issue"] for row in report["issues"]} >= {
        "missing-image-alt",
        "unnamed-control",
        "low-contrast",
    }
