import json
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse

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


def test_recipe_replay_runs_yaml_and_writes_extraction(
    tmp_path: Path, monkeypatch, capsys
) -> None:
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
    output = capsys.readouterr().out
    assert "第 1 步（导航）" in output
    assert "第 2 步（填写）" in output
    assert "第 5 步（提取）" in output
    assert "Navigated to " not in output


def test_parameterized_local_recipe_changes_results_without_mutating_recipe_or_leaking_secret(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    repository = Path(__file__).resolve().parents[1]
    example = repository / "examples" / "recipe_input_preview"
    recipe_path = example / "recipe.yaml"
    page = example / "index.html"
    original_recipe = recipe_path.read_bytes()
    profile = tmp_path / "profile"
    output_root = tmp_path / "runs"
    input_sets = (
        ("first", "blue notebook", "private-demo-token-first"),
        ("second", "red notebook", "private-demo-token-second"),
    )
    extracted_messages: list[str] = []

    for run_name, query, token in input_sets:
        assert run_cli(
            monkeypatch,
            "recipe",
            "preview",
            str(recipe_path),
            "--url",
            page.as_uri(),
            "--param",
            f"query={query}",
            "--param",
            f"api_token={token}",
        ) == 0
        preview_output = capsys.readouterr().out
        assert query in preview_output
        assert "搜索结果：" not in preview_output
        assert "api_token：已填写（敏感值已隐藏）" in preview_output
        assert token not in preview_output

        run_output = output_root / run_name
        assert run_cli(
            monkeypatch,
            "recipe",
            "replay",
            str(recipe_path),
            "--url",
            page.as_uri(),
            "--param",
            f"query={query}",
            "--param",
            f"api_token={token}",
            "--profile",
            str(profile),
            "--out",
            str(run_output),
        ) == 0
        assert token not in capsys.readouterr().out
        assert recipe_path.read_bytes() == original_recipe

        result = json.loads(
            (run_output / "search-result.json").read_text(encoding="utf-8")
        )
        extracted_messages.append(result[0]["message"])
        run_record_path = next((run_output / "runs").glob("*/run.json"))
        run_record = json.loads(run_record_path.read_text(encoding="utf-8"))
        assert run_record["status"] == "success"
        assert "api_token=REPLACE_ME" in run_record["rerun_command"]
        history_record = next((profile / "run_history").glob("*/run.json"))
        assert history_record.is_file()

    assert extracted_messages == ["搜索结果：blue notebook", "搜索结果：red notebook"]
    for directory in (output_root, profile):
        for path in directory.rglob("*"):
            if path.is_file():
                content = path.read_bytes()
                for _, _, token in input_sets:
                    assert token.encode() not in content, path


def test_recipe_replay_run_can_be_listed_shown_and_opened_from_history(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    page = tmp_path / "history.html"
    page.write_text("<main>Saved run</main>", encoding="utf-8")
    recipe_path = tmp_path / "history.yaml"
    recipe_path.write_text(
        yaml.safe_dump(
            {
                "name": "history",
                "steps": [
                    {"navigate": {"url": page.as_uri()}},
                    {"assert": {"selector": "main", "text": "Saved run"}},
                ],
            }
        ),
        encoding="utf-8",
    )
    output_dir = tmp_path / "output"
    profile = tmp_path / "profile"

    assert run_cli(
        monkeypatch,
        "recipe",
        "replay",
        str(recipe_path),
        "--out",
        str(output_dir),
        "--profile",
        str(profile),
    ) == 0

    replay_output = capsys.readouterr().out
    run_id_prefix = "运行记录 ID："
    run_record_prefix = "运行记录："
    run_id = next(
        line.removeprefix(run_id_prefix)
        for line in replay_output.splitlines()
        if line.startswith(run_id_prefix)
    )
    run_record = Path(
        next(
            line.removeprefix(run_record_prefix)
            for line in replay_output.splitlines()
            if line.startswith(run_record_prefix)
        )
    )
    assert run_record == output_dir / "runs" / run_id / "run.json"
    assert run_record.is_file()

    assert run_cli(
        monkeypatch, "recipe", "history", "list", "--profile", str(profile)
    ) == 0
    history_output = capsys.readouterr().out
    assert run_id in history_output
    assert str(profile / "run_history" / run_id / "run.json") in history_output

    assert run_cli(
        monkeypatch,
        "recipe",
        "history",
        "show",
        run_id,
        "--json",
        "--profile",
        str(profile),
    ) == 0
    displayed_record = json.loads(capsys.readouterr().out)
    assert displayed_record["run_id"] == run_id
    assert displayed_record["recipe"] == "history"

    opened_urls: list[str] = []
    monkeypatch.setattr(
        "browser_pilot.cli.webbrowser.open",
        lambda url: opened_urls.append(url) or True,
    )
    assert run_cli(
        monkeypatch,
        "recipe",
        "history",
        "open",
        run_id,
        "--profile",
        str(profile),
    ) == 0
    assert len(opened_urls) == 1
    opened_path = Path(unquote(urlparse(opened_urls[0]).path))
    assert opened_path.is_file()
    assert opened_path.is_relative_to(profile / "run_history" / run_id)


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
    tmp_path: Path, monkeypatch, capsys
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
        "--param",
        "password=top-secret",
    ) == 2

    report = (output_dir / "failure.report.md").read_text(encoding="utf-8")
    assert "- 状态：失败" in report
    assert "- 配方名称：failure" in report
    assert "- 失败步骤：第 2 步（断言）" in report
    assert "- 失败目标：main" in report
    assert "1. Navigated to " not in report
    assert "已导航至 " in report
    assert "browser-pilot recipe replay" in report
    assert "--out" in report and str(output_dir) in report
    assert "password=REPLACE_ME" in report
    assert "top-secret" not in report
    assert not (output_dir / "report.md").exists()
    screenshot = output_dir / "failure.png"
    assert screenshot.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    run_records = list((output_dir / "runs").glob("*/run.json"))
    assert len(run_records) == 1
    run_record_path = run_records[0]
    run_record = json.loads(run_record_path.read_text(encoding="utf-8"))
    assert run_record["status"] == "failed"
    assert run_record["page_title"] == ""
    assert [step["status"] for step in run_record["steps"]] == ["success", "failed"]
    assert run_record["steps"][1]["screenshot"] == "failure.png"
    assert (run_record_path.parent / "failure.report.md").is_file()
    assert (run_record_path.parent / "failure.png").read_bytes().startswith(
        b"\x89PNG\r\n\x1a\n"
    )
    error_output = capsys.readouterr().err
    assert "配方执行失败：failure" in error_output
    assert "失败步骤：第 2 步（断言）" in error_output
    assert "失败目标：main" in error_output
    assert "原始错误：" in error_output and "实际为 'Ready'" in error_output
    assert str(output_dir / "failure.report.md") in error_output
    report_command = report.split("```sh\n", 1)[1].split("\n```", 1)[0]
    assert "可手动执行以下脱敏命令重试（不会自动执行）：" in error_output
    assert report_command in error_output
    assert "password=REPLACE_ME" in error_output
    assert "top-secret" not in error_output


def test_recipe_missing_parameter_keeps_target_and_screenshot_without_report(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    page = tmp_path / "form.html"
    page.write_text("<input id='query'>", encoding="utf-8")
    recipe_path = tmp_path / "form.yaml"
    recipe_path.write_text(
        yaml.safe_dump(
            {
                "name": "参数缺失示例",
                "steps": [
                    {"navigate": {"url": page.as_uri()}},
                    {"fill": {"selector": "#query", "value": "{{param:query}}"}},
                ],
            }
        ),
        encoding="utf-8",
    )
    output_dir = tmp_path / "failed-run"
    output_dir.mkdir()
    (output_dir / "failure.report.md").mkdir()

    assert run_cli(
        monkeypatch, "recipe", "replay", str(recipe_path), "--out", str(output_dir)
    ) == 2

    error_output = capsys.readouterr().err
    assert "失败步骤：第 2 步（填写）" in error_output
    assert "失败目标：#query" in error_output
    assert "第 2 步需要参数 'query'" in error_output
    assert "失败现场报告未能保存。" in error_output
    assert f"失败现场截图：{output_dir / 'failure.png'}" in error_output
    assert (output_dir / "failure.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")


def test_recipe_replay_failure_evidence_error_does_not_replace_original(
    tmp_path: Path, monkeypatch, capsys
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
    output_dir.mkdir()
    (output_dir / "failure.png").mkdir()

    assert run_cli(
        monkeypatch,
        "recipe",
        "replay",
        str(recipe_path),
        "--out",
        str(output_dir),
        "--param",
        "password=top-secret",
    ) == 2

    report = (output_dir / "failure.report.md").read_text(encoding="utf-8")
    error_output = capsys.readouterr().err
    assert "原始错误：" in error_output
    assert "实际为 'Ready'" in error_output
    assert "失败现场报告：" in error_output
    assert "失败现场截图未能保存；请查看报告中的说明。" in error_output
    assert "（截图未能保存）" in report
    assert "实际为 'Ready'" in report
    assert "可手动执行以下脱敏命令重试（不会自动执行）：" in error_output
    assert "password=REPLACE_ME" in error_output
    assert "top-secret" not in error_output
