from pathlib import Path

import yaml

from browser_pilot.runner import run_recipe


def test_recorder_select_and_assert_steps_replay(tmp_path: Path) -> None:
    page = tmp_path / "form.html"
    page.write_text(
        "<!doctype html><label for='plan'>Plan</label>"
        "<select id='plan'><option value=''>Choose</option>"
        "<option value='community'>Community</option></select>"
        "<input id='message' value='prefilled'>"
        "<p id='confirmation'>Submission received</p>",
        encoding="utf-8",
    )
    recipe = {
        "name": "recorded-form",
        "steps": [
            {"navigate": {"url": page.as_uri()}},
            {"select": {"selector": "#plan", "value": "community"}},
            {"assert": {"selector": "#plan", "value": "community"}},
            {"fill": {"selector": "#message", "value": ""}},
            {"assert": {"selector": "#message", "value": ""}},
            {"assert": {"selector": "#confirmation", "visible": True}},
            {
                "assert": {
                    "selector": "#confirmation",
                    "text": "Submission received",
                }
            },
        ],
    }
    recipe_path = tmp_path / "recorded.yaml"
    recipe_path.write_text(yaml.safe_dump(recipe), encoding="utf-8")

    result = run_recipe(recipe_path, out=tmp_path / "results")

    report = Path(result["report"]).read_text(encoding="utf-8")
    assert "Selected community in #plan" in report
    assert "Asserted text of #confirmation" in report
