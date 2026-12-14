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


def test_extract_article_recipe_maps_page_content_and_source_url() -> None:
    recipe = load_recipe(RECIPES / "extract-article.yaml")

    assert recipe["steps"][0]["navigate"]["url"] == "{{url}}"
    assert actions(recipe) == ["navigate", "extract-table"]
    extraction = recipe["steps"][1]["extract-table"]
    assert extraction["columns"] == {
        "title": ".title",
        "body": ".body",
        "source_url": {"selector": ".source a", "attribute": "href"},
    }
