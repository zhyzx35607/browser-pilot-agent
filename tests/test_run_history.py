"""Focused coverage for persisted recipe run records."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from browser_pilot.run_history import RunHistoryStore
from browser_pilot.runner import _redact_rerun_command, run_recipe


def _recipe(path: Path, *, steps: list[dict[str, object]], name: str = "history") -> Path:
    path.write_text(
        yaml.safe_dump({"name": name, "steps": steps}),
        encoding="utf-8",
    )
    return path


def test_successful_recipe_persists_run_record_and_profile_history(
    tmp_path: Path,
) -> None:
    page = tmp_path / "success.html"
    page.write_text("<main>Ready</main><input id='name'>", encoding="utf-8")
    recipe = _recipe(
        tmp_path / "success.yaml",
        steps=[
            {"navigate": {"url": "https://unused.example/form"}},
            {"fill": {"selector": "#name", "value": "{{param:name}}"}},
            {
                "extract": {
                    "name": "content",
                    "selector": "main",
                    "fields": {"text": "text"},
                }
            },
        ],
    )
    output = tmp_path / "output"
    profile = tmp_path / "profile"

    result = run_recipe(
        recipe,
        url=page.as_uri(),
        out=output,
        profile=profile,
        params={"name": "Lin"},
    )

    run_id = result["run_id"]
    record_path = Path(result["run_record"])
    assert run_id
    assert record_path == output / "runs" / run_id / "run.json"
    assert record_path.is_file()
    record = json.loads(record_path.read_text(encoding="utf-8"))
    assert record["run_id"] == run_id
    assert record["recipe"] == "history"
    assert record["status"] == "success"
    assert record["started_at"] <= record["finished_at"]
    assert [step["action"] for step in record["steps"]] == [
        "navigate",
        "fill",
        "extract",
    ]
    assert all(step["status"] == "success" for step in record["steps"])
    assert record["executed_recipe"]["name"] == "history"
    assert record["executed_recipe"]["steps"] == [
        {"navigate": {"url": page.as_uri()}},
        {"fill": {"selector": "#name", "value": "Lin"}},
        {
            "extract": {
                "name": "content",
                "selector": "main",
                "fields": {"text": "text"},
            }
        },
    ]
    assert record["recipe_template"]["name"] == "history"
    assert record["recipe_template"]["steps"] == [
        {"navigate": {"url": page.as_uri()}},
        {"fill": {"selector": "#name", "value": "{{param:name}}"}},
        {
            "extract": {
                "name": "content",
                "selector": "main",
                "fields": {"text": "text"},
            }
        },
    ]
    source = yaml.safe_load(recipe.read_text(encoding="utf-8"))
    assert source["steps"][0]["navigate"]["url"] == "https://unused.example/form"
    assert source["steps"][1]["fill"]["value"] == "{{param:name}}"
    assert record["artifacts"]
    assert Path(result["report"]).is_file()

    history = RunHistoryStore(profile)
    summaries = history.list()
    assert len(summaries) == 1
    assert summaries[0].run_id == run_id
    assert summaries[0].recipe == "history"
    assert summaries[0].status == "success"
    assert summaries[0].step_count == 3
    assert history.resolve(run_id) == profile / "run_history" / run_id / "run.json"
    profile_record = history.get(run_id)
    assert profile_record["run_id"] == run_id
    assert profile_record["recipe_template"] == record["recipe_template"]


def test_failed_recipe_persists_failed_step_and_exception_record_path(
    tmp_path: Path,
) -> None:
    page = tmp_path / "failure.html"
    page.write_text("<main>Ready</main><input id='name'>", encoding="utf-8")
    recipe = _recipe(
        tmp_path / "failure.yaml",
        steps=[
            {"navigate": {"url": page.as_uri()}},
            {"fill": {"selector": "#name", "value": "{{param:name}}"}},
            {"assert": {"selector": "main", "text": "Expected"}},
            {"fill": {"selector": "#name", "value": "{{param:unused}}"}},
        ],
        name="failure",
    )
    output = tmp_path / "output"

    with pytest.raises(Exception) as raised:
        run_recipe(
            recipe,
            out=output,
            params={"name": "Lin", "unused": "Queued"},
        )

    error = raised.value
    run_id = getattr(error, "failure_run_id")
    record_path = Path(getattr(error, "failure_record_path"))
    assert run_id
    assert record_path == output / "runs" / run_id / "run.json"
    assert record_path.is_file()
    record = json.loads(record_path.read_text(encoding="utf-8"))
    assert record["run_id"] == run_id
    assert record["recipe"] == "failure"
    assert record["status"] == "failed"
    assert [step["status"] for step in record["steps"]] == [
        "success",
        "success",
        "failed",
        "pending",
    ]
    assert record["steps"][2]["action"] == "assert"
    assert "Expected" in record["steps"][2]["error"]
    assert "Expected" in record["error"]
    assert record["executed_recipe"]["steps"] == [
        {"navigate": {"url": page.as_uri()}},
        {"fill": {"selector": "#name", "value": "Lin"}},
        {"assert": {"selector": "main", "text": "Expected"}},
    ]
    assert record["recipe_template"]["steps"] == [
        {"navigate": {"url": page.as_uri()}},
        {"fill": {"selector": "#name", "value": "{{param:name}}"}},
        {"assert": {"selector": "main", "text": "Expected"}},
        {"fill": {"selector": "#name", "value": "{{param:unused}}"}},
    ]
    assert (output / "failure.report.md").is_file()
    assert (output / "failure.png").is_file()


@pytest.mark.parametrize(
    "command",
    [
        "browser-pilot recipe replay recipe.yaml --var password=top-secret",
        "browser-pilot recipe replay recipe.yaml --var=api_key=top-secret",
    ],
)
def test_sensitive_var_is_redacted_from_rerun_command(command: str) -> None:
    redacted_command, was_redacted = _redact_rerun_command(command)

    assert was_redacted
    assert "top-secret" not in redacted_command
    assert "REPLACE_ME" in redacted_command

