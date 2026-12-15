import json
from pathlib import Path

import yaml

from browser_pilot.cli import main
from browser_pilot.recipe_preview import (
    MissingRecipeParameter,
    PreviewConfirmationRequired,
    collect_recipe_parameters,
    prepare_recipe_preview,
)


def test_collect_recipe_parameters_scans_values_not_mapping_keys() -> None:
    recipe = {
        "steps": [
            {
                "fill": {
                    "selector": "#query",
                    "value": "{{param:query}}",
                    "metadata": {"{{param:ignored}}": "unchanged"},
                }
            }
        ]
    }

    parameters = collect_recipe_parameters(recipe)

    assert [(parameter.name, parameter.occurrences) for parameter in parameters] == [
        ("query", 1)
    ]


def test_preview_requires_all_inputs_and_explicit_confirmation() -> None:
    recipe = {"steps": [{"fill": {"selector": "#query", "value": "{{param:query}}"}}]}
    incomplete = prepare_recipe_preview(recipe)

    assert not incomplete.ready
    assert incomplete.missing == ("query",)
    try:
        incomplete.execution_recipe(confirmed=True)
    except MissingRecipeParameter as error:
        assert error.names == ("query",)
    else:
        raise AssertionError("missing input should prevent execution")

    complete = prepare_recipe_preview(recipe, {"query": "blue"})
    try:
        complete.execution_recipe()
    except PreviewConfirmationRequired:
        pass
    else:
        raise AssertionError("execution should require explicit confirmation")
    assert complete.execution_recipe(confirmed=True)["steps"][0]["fill"]["value"] == "blue"


def test_recipe_preview_cli_resolves_named_recipe_and_redacts_sensitive_values(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    profile = tmp_path / "profile"
    recipes = profile / "recipes"
    recipes.mkdir(parents=True)
    recipe_path = recipes / "login.yaml"
    recipe_path.write_text(
        yaml.safe_dump(
            {
                "name": "login",
                "steps": [
                    {"navigate": {"url": "https://old.example.test/login"}},
                    {
                        "fill": {
                            "selector": "#password",
                            "value": "{{param:password}}",
                        }
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "browser_pilot.runner.sync_playwright",
        lambda: (_ for _ in ()).throw(AssertionError("preview started a browser")),
    )
    monkeypatch.setattr(
        "sys.argv",
        [
            "browser-pilot",
            "recipe",
            "preview",
            "login",
            "--profile",
            str(profile),
            "--param",
            "password=private-value",
            "--url",
            "https://override.example.test/",
            "--json",
        ],
    )

    assert main() == 0

    output = capsys.readouterr().out
    preview = json.loads(output)
    assert preview["recipe"] == "login"
    assert preview["ready"] is True
    assert preview["browser_started"] is False
    assert preview["steps"][0]["config"]["url"] == "https://override.example.test/"
    assert preview["steps"][1]["config"]["value"] == "REPLACE_ME"
    assert "private-value" not in output


def test_recipe_preview_cli_reads_yaml_and_reports_missing_inputs(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    recipe_path = tmp_path / "lookup.yaml"
    recipe_path.write_text(
        yaml.safe_dump(
            {
                "steps": [
                    {"navigate": {"url": "https://example.test/search"}},
                    {"fill": {"selector": "#query", "value": "{{param:query}}"}},
                ]
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "sys.argv", ["browser-pilot", "recipe", "preview", str(recipe_path)]
    )

    assert main() == 0

    output = capsys.readouterr().out
    assert "query：待填写" in output
    assert "等待填写参数" in output
    assert "{{param:query}}" in output
