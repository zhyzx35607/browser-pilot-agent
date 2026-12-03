from __future__ import annotations

import yaml

from browser_pilot.recorder import serialize_recipe


def test_serialize_recipe_is_readable_yaml_with_editable_selector_candidates() -> None:
    source = {
        "name": "form-capture",
        "steps": [
            {
                "fill": {
                    "selector": "input[name=\"email\"]",
                    "selector_candidates": ["input[name=\"email\"]", "#email"],
                    "value": "person@example.test",
                    "description": "Fill 'Email'",
                }
            },
            {"select": {"selector": "select[name=\"role\"]", "value": "editor"}},
            {"assert": {"selector": "#confirmation", "text": "Saved"}},
        ],
    }

    rendered = serialize_recipe(source["name"], source["steps"])

    assert yaml.safe_load(rendered) == source
    assert "selector_candidates:" in rendered
    assert "value: person@example.test" in rendered
