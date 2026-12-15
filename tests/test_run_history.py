"""Focused coverage for persisted recipe run records."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from browser_pilot.run_history import RunHistoryStore
from browser_pilot.runner import run_recipe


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
    page.write_text("<main>Ready</main>", encoding="utf-8")
    recipe = _recipe(
        tmp_path / "success.yaml",
        steps=[
            {"navigate": {"url": page.as_uri()}},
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

    result = run_recipe(recipe, out=output, profile=profile)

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
    assert [step["action"] for step in record["steps"]] == ["navigate", "extract"]
    assert all(step["status"] == "success" for step in record["steps"])
    assert record["artifacts"]
    assert Path(result["report"]).is_file()

    history = RunHistoryStore(profile)
    summaries = history.list()
    assert len(summaries) == 1
    assert summaries[0].run_id == run_id
    assert summaries[0].recipe == "history"
    assert summaries[0].status == "success"
    assert summaries[0].step_count == 2
    assert history.resolve(run_id) == profile / "run_history" / run_id / "run.json"
    assert history.get(run_id)["run_id"] == run_id


def test_failed_recipe_persists_failed_step_and_exception_record_path(
    tmp_path: Path,
) -> None:
    page = tmp_path / "failure.html"
    page.write_text("<main>Ready</main>", encoding="utf-8")
    recipe = _recipe(
        tmp_path / "failure.yaml",
        steps=[
            {"navigate": {"url": page.as_uri()}},
            {"assert": {"selector": "main", "text": "Expected"}},
        ],
        name="failure",
    )
    output = tmp_path / "output"

    with pytest.raises(Exception) as raised:
        run_recipe(recipe, out=output)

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
    assert [step["status"] for step in record["steps"]] == ["success", "failed"]
    assert record["steps"][1]["action"] == "assert"
    assert "Expected" in record["steps"][1]["error"]
    assert "Expected" in record["error"]
    assert (output / "failure.report.md").is_file()
    assert (output / "failure.png").is_file()

