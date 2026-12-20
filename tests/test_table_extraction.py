import csv
import json
import sys
from pathlib import Path

import pytest

from browser_pilot.cli import main

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
SOURCE_URL = (EXAMPLES / "table_fixture.html").resolve().as_uri()
EXPECTED_ROWS = [
    {
        "Product": "Amber mug",
        "Price": "12.50",
        "SKU": "MUG-001",
        "来源页": SOURCE_URL,
    },
    {
        "Product": "Linen towel",
        "Price": "18.00",
        "SKU": "TOWEL-002",
        "来源页": SOURCE_URL,
    },
    {
        "Product": "Birch tray",
        "Price": "24.00",
        "SKU": "TRAY-003",
        "来源页": SOURCE_URL,
    },
    {
        "Product": "Ceramic bowl",
        "Price": "16.75",
        "SKU": "BOWL-004",
        "来源页": SOURCE_URL,
    },
]


@pytest.mark.parametrize("extension", ["csv", "json"])
def test_extract_cli_exports_rows_and_final_page_screenshot(
    extension: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = tmp_path / f"products.{extension}"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "browser-pilot",
            "extract",
            str(EXAMPLES / "table_recipe.yaml"),
            "--out",
            str(output),
        ],
    )

    assert main() == 0

    if extension == "csv":
        with output.open(encoding="utf-8", newline="") as file:
            rows = list(csv.DictReader(file))
    else:
        rows = json.loads(output.read_text(encoding="utf-8"))
    assert rows == EXPECTED_ROWS
    screenshot = output.with_suffix(".png")
    assert screenshot.is_file()
    assert screenshot.stat().st_size > 0

    report = output.with_suffix(".report.md").read_text(encoding="utf-8")
    assert "products: 4 rows extracted, 1 skipped, 2 page(s) visited" in report
    assert "![Final page screenshot](products.png)" in report


def test_extract_cli_reports_invalid_output_extension_in_chinese(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "browser-pilot",
            "extract",
            str(EXAMPLES / "table_recipe.yaml"),
            "--out",
            str(tmp_path / "products.txt"),
        ],
    )

    assert main() == 2
    assert "提取结果文件扩展名必须是 .csv 或 .json" in capsys.readouterr().err
