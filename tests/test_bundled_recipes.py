import csv
import json
import sys
from pathlib import Path

import pytest
import yaml

from browser_pilot.cli import _resolve_recipe_target, main
from browser_pilot.recipe_recorder.store import RecipeStore
from browser_pilot.runner import load_recipe


RECIPES = Path(__file__).resolve().parents[1] / "recipes"


def write_recipe(path: Path, name: str = "local-override") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(
            {"name": name, "steps": [{"navigate": {"url": "about:blank"}}]}
        ),
        encoding="utf-8",
    )
    return path


def write_article_page(path: Path) -> Path:
    path.write_text(
        "<!doctype html><html><head><title>Recipe fixture</title></head><body>"
        "<table id='article-record'><tbody><tr>"
        "<td class='title'>Installed recipe</td>"
        "<td class='body'>Resolved outside the checkout.</td>"
        "<td class='source'><a href='https://example.test/source'>Source</a></td>"
        "</tr></tbody></table></body></html>",
        encoding="utf-8",
    )
    return path


@pytest.mark.parametrize("name", ["collect-links", "extract-article", "local-form"])
@pytest.mark.parametrize(
    "target_template", ["{name}", "{name}.yaml", "recipes/{name}.yaml"]
)
def test_recipe_target_resolves_bundled_recipe_outside_checkout(
    tmp_path: Path, monkeypatch, name: str, target_template: str
) -> None:
    monkeypatch.chdir(tmp_path)
    filename = f"{name}.yaml"
    target = target_template.format(name=name)

    resolved = _resolve_recipe_target(target, RecipeStore(tmp_path / "profile"))

    assert resolved.is_file()
    assert load_recipe(resolved) == load_recipe(RECIPES / filename)


@pytest.mark.parametrize(
    "target",
    [
        "collect-links",
        "collect-links.yaml",
        "recipes/collect-links.yaml",
        "private/collect-links.yaml",
    ],
)
def test_existing_recipe_file_precedes_saved_and_bundled_recipes(
    tmp_path: Path, monkeypatch, target: str
) -> None:
    monkeypatch.chdir(tmp_path)
    local_path = write_recipe(tmp_path / target)
    store = RecipeStore(tmp_path / "profile")
    store.save("collect-links", [{"navigate": {"url": "about:blank"}}])

    resolved = _resolve_recipe_target(target, store)

    assert resolved == local_path.resolve()
    assert load_recipe(resolved)["name"] == "local-override"


def test_existing_absolute_recipe_path_precedes_bundled_recipe(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.chdir(tmp_path)
    local_path = write_recipe(tmp_path / "private" / "collect-links.yaml")

    resolved = _resolve_recipe_target(
        str(local_path), RecipeStore(tmp_path / "profile")
    )

    assert resolved == local_path.resolve()
    assert load_recipe(resolved)["name"] == "local-override"


@pytest.mark.parametrize("name", ["collect-links", "extract-article", "local-form"])
def test_saved_bare_recipe_name_precedes_bundled_recipe(
    tmp_path: Path, monkeypatch, name: str
) -> None:
    monkeypatch.chdir(tmp_path)
    store = RecipeStore(tmp_path / "profile")
    saved = store.save(name, [{"navigate": {"url": "about:blank"}}])

    assert _resolve_recipe_target(name, store) == saved.path


@pytest.mark.parametrize(
    "target",
    [
        "private/collect-links.yaml",
        "private/recipes/collect-links.yaml",
        "private/collect-links",
        "../collect-links.yaml",
        "recipes/missing-recipe.yaml",
        "~/recipes/collect-links.yaml",
    ],
)
def test_missing_explicit_recipe_path_does_not_fall_back_by_basename(
    tmp_path: Path, monkeypatch, target: str
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    store = RecipeStore(tmp_path / "profile")
    store.save("collect-links", [{"navigate": {"url": "about:blank"}}])

    with pytest.raises(FileNotFoundError):
        _resolve_recipe_target(target, store)


def test_missing_absolute_recipe_path_does_not_fall_back_by_basename(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.chdir(tmp_path)
    store = RecipeStore(tmp_path / "profile")
    store.save("collect-links", [{"navigate": {"url": "about:blank"}}])

    with pytest.raises(FileNotFoundError):
        _resolve_recipe_target(str(tmp_path / "collect-links.yaml"), store)


@pytest.mark.parametrize("target", ["~/collect-links.yaml", "~/recipes/collect-links.yaml"])
def test_recipe_target_expands_user_path_before_bundled_lookup(
    tmp_path: Path, monkeypatch, target: str
) -> None:
    monkeypatch.chdir(tmp_path)
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    local_path = write_recipe(home / target.removeprefix("~/"))

    assert _resolve_recipe_target(
        target, RecipeStore(tmp_path / "profile")
    ) == local_path.resolve()


def test_unknown_bare_recipe_name_remains_an_error(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)

    with pytest.raises((KeyError, FileNotFoundError)):
        _resolve_recipe_target("missing-recipe", RecipeStore(tmp_path / "profile"))


@pytest.mark.parametrize(
    "target",
    [
        "missing-recipe",
        "missing-recipe.yaml",
        "private/extract-article.yaml",
        "~/recipes/extract-article.yaml",
    ],
)
def test_extract_with_explicit_url_records_missing_recipe_failure(
    tmp_path: Path, monkeypatch, capsys, target: str
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    output = tmp_path / "output" / "article.json"
    profile = tmp_path / "profile"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "browser-pilot",
            "extract",
            target,
            "--url",
            "about:blank",
            "--out",
            str(output),
            "--profile",
            str(profile),
        ],
    )

    assert main() == 2

    stderr = capsys.readouterr().err
    records = list(output.parent.glob("runs/*/run.json"))
    assert len(records) == 1
    record_path = records[0]
    record = json.loads(record_path.read_text(encoding="utf-8"))
    assert record["status"] == "failed"
    assert record["steps"] == []
    assert record["error"] == f"找不到配方文件：{Path(target).expanduser()}"
    assert record_path.parent.name == record["run_id"]
    assert f"运行记录 ID：{record['run_id']}" in stderr
    assert f"运行记录：{record_path}" in stderr
    history_records = list(profile.glob("run_history/*/run.json"))
    assert history_records == [profile / "run_history" / record["run_id"] / "run.json"]
    assert json.loads(history_records[0].read_text(encoding="utf-8")) == record
    assert not output.exists()


@pytest.mark.parametrize(
    "command",
    [
        ("run", "collect-links"),
        ("extract", "recipes/extract-article.yaml"),
        ("recipe", "replay", "extract-article"),
    ],
)
def test_cli_executes_bundled_recipe_outside_checkout(
    tmp_path: Path, monkeypatch, capsys, command: tuple[str, ...]
) -> None:
    monkeypatch.chdir(tmp_path)
    page = write_article_page(tmp_path / "article.html")
    is_extract = command[0] == "extract"
    output = tmp_path / "output"
    target = output / "article.json" if is_extract else output
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "browser-pilot",
            *command,
            "--url",
            page.as_uri(),
            "--out",
            str(target),
            "--profile",
            str(tmp_path / "profile"),
        ],
    )

    result = main()

    assert result == 0, capsys.readouterr().err
    if command[0] == "run":
        assert json.loads((output / "links.json").read_text(encoding="utf-8")) == [
            {"text": "Source", "href": "https://example.test/source"}
        ]
        assert (output / "links.csv").is_file()
        assert (output / "page.png").is_file()
    else:
        if is_extract:
            extracted = json.loads(
                (output / "article.json").read_text(encoding="utf-8")
            )
        else:
            with (output / "article.csv").open(encoding="utf-8", newline="") as stream:
                extracted = list(csv.DictReader(stream))
        assert extracted == [
            {
                "title": "Installed recipe",
                "body": "Resolved outside the checkout.",
                "source_url": "https://example.test/source",
            }
        ]
        screenshot = "article.png" if is_extract else "article-final.png"
        assert (output / screenshot).is_file()
    report = "article.report.md" if is_extract else "report.md"
    assert (output / report).is_file()


def test_extract_expands_user_recipe_path_and_preserves_relative_navigation(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    monkeypatch.chdir(tmp_path)
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    recipe_path = home / "recipes" / "extract-article.yaml"
    recipe_path.parent.mkdir(parents=True)
    write_article_page(recipe_path.parent / "article.html")
    recipe = load_recipe(RECIPES / "extract-article.yaml")
    recipe["steps"][0]["navigate"]["url"] = "article.html"
    recipe_path.write_text(yaml.safe_dump(recipe), encoding="utf-8")
    output = tmp_path / "article.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "browser-pilot",
            "extract",
            "~/recipes/extract-article.yaml",
            "--out",
            str(output),
            "--profile",
            str(tmp_path / "profile"),
        ],
    )

    result = main()

    assert result == 0, capsys.readouterr().err
    assert json.loads(output.read_text(encoding="utf-8")) == [
        {
            "title": "Installed recipe",
            "body": "Resolved outside the checkout.",
            "source_url": "https://example.test/source",
        }
    ]
    assert output.with_suffix(".png").is_file()
    assert output.with_suffix(".report.md").is_file()


@pytest.mark.parametrize(
    "command", [("run",), ("extract",), ("recipe", "validate"), ("recipe", "replay")]
)
def test_recipe_cli_help_mentions_bundled_recipes(
    monkeypatch, capsys, command: tuple[str, ...]
) -> None:
    monkeypatch.setattr(sys, "argv", ["browser-pilot", *command, "--help"])

    with pytest.raises(SystemExit) as result:
        main()

    assert result.value.code == 0
    assert "内置配方" in capsys.readouterr().out
