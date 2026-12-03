from pathlib import Path

from browser_pilot import load_recipe


RECIPES = Path(__file__).resolve().parents[1] / "recipes"


def actions(recipe: dict) -> list[str]:
    return [next(iter(step)) for step in recipe["steps"]]


def test_collect_links_recipe_parses_extraction_and_screenshot() -> None:
    recipe = load_recipe(RECIPES / "collect-links.yaml")

    assert recipe["format"] == "both"
    assert actions(recipe) == ["navigate", "wait-for", "extract", "screenshot"]
    extraction = recipe["steps"][2]["extract"]
    assert extraction["fields"] == {
        "text": "text",
        "href": {"attribute": "href"},
    }


def test_local_form_recipe_parses_two_step_workflow() -> None:
    recipe = load_recipe(RECIPES / "local-form.yaml")

    assert "{{url}}" in recipe["steps"][0]["navigate"]["url"]
    assert actions(recipe) == [
        "navigate",
        "fill",
        "fill",
        "click",
        "wait-for",
        "fill",
        "fill",
        "screenshot",
        "click",
        "wait-for",
        "extract",
        "screenshot",
    ]
