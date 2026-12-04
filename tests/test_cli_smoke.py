import csv
import json
import subprocess
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_demo_cli_writes_report_export_and_screenshots(tmp_path: Path) -> None:
    result = subprocess.run(
        ["uv", "run", "browser-pilot", "demo", "--out", str(tmp_path)],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )

    output_dir = tmp_path / "demo"
    report = output_dir / "report.md"
    assert "Completed local-form." in result.stdout
    assert f"Report: {report}" in result.stdout
    report_text = report.read_text(encoding="utf-8")
    assert "# Browser Pilot run: local-form" in report_text
    assert "11. Extracted 1 rows as json, csv" in report_text

    assert json.loads((output_dir / "submission.json").read_text(encoding="utf-8")) == [
        {"message": "Request received"}
    ]
    with (output_dir / "submission.csv").open(encoding="utf-8", newline="") as file:
        assert list(csv.DictReader(file)) == [{"message": "Request received"}]
    assert json.loads((output_dir / "form-submission.json").read_text(encoding="utf-8")) == {
        "name": "Taylor Example",
        "email": "taylor@example.test",
        "project": "Browser pilot",
        "details": "A repeatable two-step form submission.",
    }

    for screenshot in ("form-ready.png", "form-submitted.png"):
        screenshot_path = output_dir / screenshot
        assert screenshot_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")


def test_page_watch_text_normalization_and_accept_preserves_metadata(tmp_path: Path) -> None:
    from browser_pilot.page_watch.store import WatchStore, normalize_text

    assert normalize_text("  $29.99\n  per   item ") == "$29.99 per item"
    store = WatchStore(tmp_path)
    original = store.add(
        "price", "https://example.test", "#price", " $29.99 ", "2026-12-04T00:00:00+00:00"
    )

    accepted = store.accept(
        original, "$34.99", "2026-12-04T00:01:00+00:00"
    )

    assert accepted.baseline_text == "$34.99"
    assert accepted.baseline_captured_at == "2026-12-04T00:01:00+00:00"
    assert accepted.url == original.url and accepted.selector == original.selector
    assert store.get("PRICE") == accepted
