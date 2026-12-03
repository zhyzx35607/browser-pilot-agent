import json
import subprocess
from pathlib import Path

from browser_pilot.cli import build_parser

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_form_fill_cli_options() -> None:
    args = build_parser().parse_args(
        [
            "form-fill",
            "https://example.test/form",
            "--data",
            "record.json",
            "--headed",
            "--submit",
        ]
    )

    assert args.command == "form-fill"
    assert args.data == Path("record.json")
    assert args.out == Path("results")
    assert args.headed is True
    assert args.submit is True


def test_form_fill_cli_shows_matches_and_saves_review_screenshot(tmp_path: Path) -> None:
    form_path = tmp_path / "form.html"
    form_path.write_text(
        "<!doctype html><html><body><form>"
        '<label for="full-name">Full name</label>'
        '<input id="full-name" name="full_name">'
        '<label for="email">Work email</label>'
        '<input id="email" name="email">'
        "</form></body></html>",
        encoding="utf-8",
    )
    record_path = tmp_path / "record.json"
    record_path.write_text(
        json.dumps(
            {
                "Full name": "Jordan Example",
                "Work email": "jordan@example.test",
                "Unknown field": "leave me out",
            }
        ),
        encoding="utf-8",
    )
    output_dir = tmp_path / "artifacts"

    result = subprocess.run(
        [
            "uv",
            "run",
            "browser-pilot",
            "form-fill",
            form_path.as_uri(),
            "--data",
            str(record_path),
            "--out",
            str(output_dir),
        ],
        cwd=PROJECT_ROOT,
        input="\n",
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )

    assert "Matched Full name (Full name): Jordan Example" in result.stdout
    assert "Matched Work email (Work email): jordan@example.test" in result.stdout
    assert "Unmatched fields: Unknown field" in result.stdout
    assert "Form was not submitted." in result.stdout
    screenshots = list(output_dir.glob("*.png"))
    assert len(screenshots) == 1
    assert screenshots[0].read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
