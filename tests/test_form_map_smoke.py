from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from browser_pilot.form_map.scanner import scan_fields
from browser_pilot.form_map.view import show_form_map


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SAMPLE_FORM = PROJECT_ROOT / "examples" / "form_map" / "form.html"


def test_form_map_cli_scans_and_locates_local_form(tmp_path: Path) -> None:
    output = tmp_path / "form-map.json"
    profile = tmp_path / "browser-profile"
    command = [
        sys.executable,
        "-m",
        "browser_pilot.cli",
        "form-map",
        SAMPLE_FORM.resolve().as_uri(),
        "--out",
        str(output),
        "--profile",
        str(profile),
    ]

    scan = subprocess.run(
        command, cwd=PROJECT_ROOT, capture_output=True, text=True, timeout=120
    )

    assert scan.returncode == 0, scan.stdout + scan.stderr
    fields = json.loads(output.read_text(encoding="utf-8"))["fields"]
    by_name = {field["name"]: field for field in fields}
    assert by_name["applicant"]["label"] == "申请人姓名 *"
    assert by_name["applicant"]["type"] == "text"
    assert by_name["applicant"]["required"] is True
    assert by_name["team"]["type"] == "select-one"
    assert by_name["start_date"]["label"] == "预计开始日期"
    assert by_name["approval"]["disabled"] is True
    assert "request_id" not in by_name
    assert by_name["notes"]["type"] == "textarea"
    assert by_name["notes"]["position"]["y"] > by_name["applicant"]["position"]["y"]

    locate = subprocess.run(
        [*command, "--locate", by_name["notes"]["id"]],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert locate.returncode == 0, locate.stdout + locate.stderr
    result = json.loads(output.read_text(encoding="utf-8"))
    assert result["located"]["id"] == by_name["notes"]["id"]
    assert result["located"]["position"]["y"] > 0


def test_form_map_view_click_scrolls_and_highlights_field() -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1100, "height": 700})
        try:
            page.goto(SAMPLE_FORM.resolve().as_uri(), wait_until="domcontentloaded")
            page.evaluate("""() => {
              const frame = document.createElement('iframe');
              frame.hidden = true;
              frame.srcdoc = '<input name="hidden_frame_field">';
              document.body.append(frame);
            }""")
            page.frame_locator("iframe[hidden]").locator(
                '[name="hidden_frame_field"]'
            ).wait_for(state="attached")
            fields = scan_fields(page)
            assert all(field["name"] != "hidden_frame_field" for field in fields)
            target = next(field for field in fields if field["name"] == "notes")
            show_form_map(page, fields)

            panel = page.locator("[data-browser-pilot-form-map]")
            panel.locator(f'button[data-field-id="{target["id"]}"]').click()

            control = page.locator("#notes")
            expect(control).to_have_attribute("data-browser-pilot-form-map-highlight", "true")
            assert page.evaluate("window.scrollY") > 0
            expect(panel.locator('[role="status"]')).to_have_text("已定位并高亮「补充说明」")
        finally:
            browser.close()
