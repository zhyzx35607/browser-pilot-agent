import json
import sys
from pathlib import Path

import yaml

from browser_pilot.cli import main


def run_cli(monkeypatch, *arguments: str) -> int:
    monkeypatch.setattr(sys, "argv", ["browser-pilot", *arguments])
    return main()


def test_recipe_create_and_validate_named_yaml(tmp_path: Path, monkeypatch, capsys) -> None:
    profile = tmp_path / "profile"

    result = run_cli(
        monkeypatch,
        "recipe",
        "create",
        "lookup",
        "--url",
        "https://example.test/search",
        "--fill",
        "#query=blue=green",
        "--click",
        "button[type=submit]",
        "--profile",
        str(profile),
    )

    recipe_path = profile / "recipes" / "lookup.yaml"
    recipe = yaml.safe_load(recipe_path.read_text(encoding="utf-8"))
    assert result == 0
    assert [next(iter(step)) for step in recipe["steps"]] == [
        "navigate",
        "click",
        "fill",
    ]
    assert recipe["steps"][2]["fill"] == {
        "selector": "#query",
        "value": "blue=green",
    }

    assert run_cli(
        monkeypatch, "recipe", "validate", "lookup", "--profile", str(profile)
    ) == 0
    assert "有效" in capsys.readouterr().out


def test_recipe_replay_runs_yaml_and_writes_extraction(tmp_path: Path, monkeypatch) -> None:
    page = tmp_path / "search.html"
    page.write_text(
        "<input id='query' value=''>"
        "<button onclick=\"document.querySelector('#result').textContent = "
        "document.querySelector('#query').value\">Search</button>"
        "<p id='result'></p>",
        encoding="utf-8",
    )
    recipe_path = tmp_path / "lookup.yaml"
    recipe_path.write_text(
        yaml.safe_dump(
            {
                "name": "lookup",
                "steps": [
                    {"navigate": {"url": "{{url}}"}},
                    {
                        "fill": {
                            "selector": "#query",
                            "value": "{{param:query}}",
                        }
                    },
                    {"click": {"selector": "button"}},
                    {"wait-for": {"selector": "#result"}},
                    {
                        "extract": {
                            "name": "query-value",
                            "selector": "#result",
                            "fields": {"text": "text"},
                        }
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    output_dir = tmp_path / "run"

    assert run_cli(
        monkeypatch,
        "recipe",
        "replay",
        str(recipe_path),
        "--url",
        page.as_uri(),
        "--param",
        "query=blue=green",
        "--out",
        str(output_dir),
    ) == 0

    extracted = json.loads((output_dir / "query-value.json").read_text(encoding="utf-8"))
    assert extracted == [{"text": "blue=green"}]
    assert (output_dir / "report.md").is_file()


def test_recipe_replay_keeps_report_and_screenshot_under_out_with_export(
    tmp_path: Path, monkeypatch
) -> None:
    page = tmp_path / "table.html"
    page.write_text(
        "<table id='items'><tbody><tr><td>Widget</td><td>3</td></tr></tbody></table>",
        encoding="utf-8",
    )
    recipe_path = tmp_path / "table.yaml"
    recipe_path.write_text(
        yaml.safe_dump(
            {
                "name": "items",
                "steps": [
                    {"navigate": {"url": page.as_uri()}},
                    {
                        "extract-table": {
                            "name": "items",
                            "selector": "#items",
                            "columns": {
                                "name": "td:nth-child(1)",
                                "quantity": "td:nth-child(2)",
                            },
                        }
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    output_dir = tmp_path / "run"
    exported_rows = tmp_path / "exported-items.csv"

    assert run_cli(
        monkeypatch,
        "recipe",
        "replay",
        str(recipe_path),
        "--output-file",
        str(exported_rows),
        "--out",
        str(output_dir),
    ) == 0

    assert exported_rows.read_text(encoding="utf-8").splitlines() == [
        "name,quantity",
        "Widget,3",
    ]
    screenshot = output_dir / "items-final.png"
    assert screenshot.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    assert (output_dir / "report.md").is_file()
    assert not exported_rows.with_suffix(".png").exists()
    assert not exported_rows.with_suffix(".report.md").exists()


def test_recipe_replay_failure_keeps_completed_step_evidence(
    tmp_path: Path, monkeypatch
) -> None:
    page = tmp_path / "failure.html"
    page.write_text("<main>Ready</main>", encoding="utf-8")
    recipe_path = tmp_path / "failure.yaml"
    recipe_path.write_text(
        yaml.safe_dump(
            {
                "name": "failure",
                "steps": [
                    {"navigate": {"url": page.as_uri()}},
                    {"assert": {"selector": "main", "text": "Expected"}},
                ],
            }
        ),
        encoding="utf-8",
    )
    output_dir = tmp_path / "failed-run"

    assert run_cli(
        monkeypatch,
        "recipe",
        "replay",
        str(recipe_path),
        "--out",
        str(output_dir),
    ) == 2

    report = (output_dir / "failure.report.md").read_text(encoding="utf-8")
    assert "Status: failed" in report
    assert "Failed step: step 2 (assert)" in report
    assert "1. Navigated to " in report
    screenshot = output_dir / "failure.png"
    assert screenshot.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
