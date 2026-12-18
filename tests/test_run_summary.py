from __future__ import annotations

import json
import shlex
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import pytest

from browser_pilot.run_summary import (
    FailureSummary,
    RunSummary,
    build_run_summary,
    render_run_summary,
    write_run_summary,
)
from browser_pilot.runner import (
    _redact_rerun_command,
    _suggest_rerun_command,
    _write_run_record,
)


def test_build_summary_merges_runtime_extraction_data_with_run_record(
    tmp_path: Path,
) -> None:
    record_path = tmp_path / "run.json"
    record_path.write_text(
        json.dumps(
            {
                "run_id": "run-123",
                "recipe": "订单查询",
                "status": "success",
                "started_at": "2026-12-17T10:00:00+00:00",
                "finished_at": "2026-12-17T10:01:00+00:00",
                "page_title": "订单列表",
                "url": "https://example.test/orders",
                "steps": [
                    {
                        "step": 1,
                        "action": "navigate",
                        "status": "success",
                        "result": "Navigated",
                        "artifacts": [],
                    },
                    {
                        "step": 2,
                        "action": "extract-table",
                        "status": "success",
                        "target": "table.orders",
                        "result": "Extracted rows",
                        "artifacts": ["orders.csv", "orders-final.png"],
                        "screenshot": "orders-final.png",
                    },
                ],
                "artifacts": ["orders.csv", "orders-final.png", "report.md"],
                "report": "report.md",
                "screenshot": "orders-final.png",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    runtime_result = {
        "run_record": str(record_path),
        "steps": ["1. Navigated", "2. Extracted 2 rows"],
        "step_results": [
            {"step": 1, "action": "navigate", "result": "Navigated"},
            {"step": 2, "action": "extract-table", "result": "Extracted 2 rows"},
        ],
        "extracted": {"订单": [{"编号": "A-1"}, {"编号": "A-2"}]},
        "extraction_stats": {
            "订单": {
                "rows_seen": 3,
                "rows_extracted": 2,
                "rows_skipped": 1,
                "pages_visited": 2,
            }
        },
        "extraction_counts": {"订单": {"extracted": 2, "skipped": 1}},
    }

    summary = build_run_summary(runtime_result)

    assert summary.run_id == "run-123"
    assert summary.recipe == "订单查询"
    assert summary.status == "success"
    assert summary.run_record == str(record_path)
    assert summary.page_title == "订单列表"
    assert summary.steps[1].action == "extract-table"
    assert summary.steps[1].status == "success"
    assert summary.steps[1].result == "Extracted rows"
    assert len(summary.extractions) == 1
    extraction = summary.extractions[0]
    assert extraction.name == "订单"
    assert extraction.row_count == 2
    assert extraction.rows_extracted == 2
    assert extraction.rows_skipped == 1
    assert extraction.pages_visited == 2
    assert extraction.stats["rows_seen"] == 3
    assert extraction.counts == {"extracted": 2, "skipped": 1}
    assert extraction.artifacts == ["orders.csv", "orders-final.png"]


def test_failed_and_pending_steps_keep_failure_evidence_references() -> None:
    summary = build_run_summary(
        {
            "run_id": "failed-1",
            "recipe": "中文配方",
            "status": "failed",
            "steps": [
                {"step": 1, "action": "navigate", "status": "success"},
                {
                    "step": 2,
                    "action": "assert",
                    "status": "failed",
                    "target": "#result",
                    "error": "找不到预期文本",
                    "artifacts": ["failure.report.md", "failure.png"],
                    "screenshot": "failure.png",
                },
                {"step": 3, "action": "extract", "status": "pending"},
            ],
            "artifacts": ["failure.report.md", "failure.png"],
            "rerun_command": "browser-pilot run recipe.yaml",
        }
    )

    assert [step.status for step in summary.steps] == ["success", "failed", "pending"]
    assert summary.failure is not None
    assert summary.failure.step == 2
    assert summary.failure.action == "assert"
    assert summary.failure.target == "#result"
    assert summary.failure.error == "找不到预期文本"
    assert summary.failure.report == "failure.report.md"
    assert summary.failure.screenshot == "failure.png"
    assert summary.failure.rerun_command == "browser-pilot run recipe.yaml"

    markdown = render_run_summary(summary)
    assert "修正后手动重新运行" in markdown
    assert "从第一步执行整个配方" in markdown
    assert "可能重复提交表单、下载文件" in markdown
    assert "请在检查后手动执行命令" in markdown
    assert "```sh\nbrowser-pilot run recipe.yaml\n```" in markdown
    assert "REPLACE_ME" not in markdown


def test_failure_summary_explains_redacted_rerun_values() -> None:
    command = "browser-pilot recipe replay recipe.yaml --param password=REPLACE_ME"
    markdown = render_run_summary({"status": "failed", "rerun_command": command})

    assert "敏感值已使用 `REPLACE_ME` 隐藏" in markdown
    assert "请在执行前替换为实际值" in markdown
    assert f"```sh\n{command}\n```" in markdown


def test_external_legacy_record_redacts_url_and_nested_rerun_command(
    tmp_path: Path,
) -> None:
    url = (
        "https://operator:legacy-url-password@example.test/orders"
        "?access_token=legacy-query-token&region=west#password=legacy-fragment-password"
    )
    command = shlex.join(
        [
            "browser-pilot",
            "recipe",
            "replay",
            "recipe.yaml",
            "--url",
            url,
            "--param",
            "password=legacy-param-password",
        ]
    )
    record_path = tmp_path / "run.json"
    record_path.write_text(
        json.dumps(
            {
                "status": "failed",
                "url": url,
                "failure": {"rerun_command": command},
            }
        ),
        encoding="utf-8",
    )

    summary = build_run_summary(record_path)
    rendered_json = render_run_summary(summary, "json")
    rendered_markdown = render_run_summary(summary)

    for secret in (
        "legacy-url-password",
        "legacy-query-token",
        "legacy-fragment-password",
        "legacy-param-password",
    ):
        assert secret not in json.dumps(summary.to_dict())
        assert secret not in rendered_json
        assert secret not in rendered_markdown
    assert "region=west" in rendered_json
    assert "REPLACE_ME" in rendered_markdown


def test_direct_run_summary_redacts_url_and_rerun_commands_on_output() -> None:
    url = "https://operator:direct-url-password@example.test/?token=direct-token"
    command = shlex.join(
        [
            "browser-pilot",
            "recipe",
            "replay",
            "recipe.yaml",
            "--param",
            "api_key=direct-api-key",
        ]
    )
    summary = RunSummary(
        status="failed",
        url=url,
        rerun_command=command,
        failure=FailureSummary(rerun_command=command),
    )

    rendered_json = render_run_summary(summary, "json")
    rendered_markdown = render_run_summary(summary)

    for secret in ("direct-url-password", "direct-token", "direct-api-key"):
        assert secret not in json.dumps(summary.to_dict())
        assert secret not in rendered_json
        assert secret not in rendered_markdown
    assert "REPLACE_ME" in rendered_json
    assert "REPLACE_ME" in rendered_markdown


@pytest.mark.parametrize("status", ["success", "failed"])
def test_run_record_redacts_rerun_command_in_all_archives(
    tmp_path: Path, status: str
) -> None:
    command = shlex.join(
        [
            "browser-pilot",
            "recipe",
            "replay",
            "recipe with spaces.yaml",
            "--url",
            "https://operator:record-password@example.test/?token=record-token&region=west",
            "--param",
            "api_key=record-api-key",
        ]
    )
    timestamp = datetime.now(timezone.utc)
    profile = tmp_path / "profile"
    record_path, _, _ = _write_run_record(
        output_dir=tmp_path,
        run_id="redacted-run",
        recipe_name="recipe",
        recipe_path=tmp_path / "recipe with spaces.yaml",
        status=status,
        started=timestamp,
        finished=timestamp,
        page_title="",
        page_url="https://example.test/",
        step_records=[],
        artifacts=[],
        report_path=None,
        screenshot_path=None,
        error=None,
        rerun_command=command,
        profile=profile,
    )

    history_path = profile / "run_history" / "redacted-run" / "run.json"
    assert history_path.read_text(encoding="utf-8") == record_path.read_text(
        encoding="utf-8"
    )
    summary = build_run_summary(record_path)
    assert summary.rerun_command is not None
    assert shlex.split(summary.rerun_command)[-1] == "api_key=REPLACE_ME"
    assert "region=west" in summary.rerun_command
    for secret in ("record-password", "record-token", "record-api-key"):
        assert secret not in record_path.read_text(encoding="utf-8")
        assert secret not in render_run_summary(summary, "json")


@pytest.mark.parametrize("option", ["--u", "--ur", "--url"])
@pytest.mark.parametrize("equals_form", [False, True])
def test_rerun_redaction_accepts_url_option_abbreviations(
    option: str, equals_form: bool
) -> None:
    url = "https://operator:abbreviated-password@example.test/?token=abbreviated-token"
    option_arguments = [f"{option}={url}"] if equals_form else [option, url]
    command, redacted = _redact_rerun_command(
        shlex.join(["browser-pilot", "recipe", "replay", "recipe.yaml", *option_arguments])
    )

    assert redacted
    assert "abbreviated-password" not in command
    assert "abbreviated-token" not in command
    assert "REPLACE_ME" in command


@pytest.mark.parametrize("option", ["--par", "--para", "--param"])
@pytest.mark.parametrize("equals_form", [False, True])
@pytest.mark.parametrize(
    "parameter",
    [
        "password=abbreviated-password",
        "endpoint=https://operator:abbreviated-password@example.test/?token=abbreviated-token&region=west",
    ],
)
def test_rerun_redaction_accepts_parameter_abbreviations_and_url_values(
    option: str, equals_form: bool, parameter: str
) -> None:
    option_arguments = [f"{option}={parameter}"] if equals_form else [option, parameter]
    command, redacted = _redact_rerun_command(
        shlex.join(["browser-pilot", "recipe", "replay", "recipe.yaml", *option_arguments])
    )

    assert redacted
    assert "abbreviated-password" not in command
    assert "abbreviated-token" not in command
    assert "REPLACE_ME" in command


def test_rerun_redaction_preserves_non_sensitive_parameter_values() -> None:
    arguments = [
        "browser-pilot",
        "recipe",
        "replay",
        "recipe with spaces.yaml",
        "--param",
        "endpoint=https://example.test/?region=north+west&tag=a%2Bb&empty=#tab=1",
        "--param",
        "query=a?#",
        "--param",
        "note=Blue mug / Ready",
        "--out",
        "results with spaces",
    ]

    command, redacted = _redact_rerun_command(shlex.join(arguments))

    assert not redacted
    assert shlex.split(command) == arguments


@pytest.mark.parametrize("name", ["pwd", "passphrase", "密码"])
def test_rerun_redaction_hides_password_aliases(name: str) -> None:
    command, redacted = _redact_rerun_command(
        shlex.join(
            [
                "browser-pilot",
                "recipe",
                "replay",
                "recipe.yaml",
                "--url",
                f"https://example.test/?{quote(name)}=query-password",
                "--param",
                f"{name}=parameter-password",
            ]
        )
    )

    assert redacted
    assert "query-password" not in command
    assert "parameter-password" not in command


def test_rerun_redaction_hides_percent_encoded_parameter_name() -> None:
    encoded_name = quote("密码")
    command, redacted = _redact_rerun_command(
        shlex.join(
            [
                "browser-pilot",
                "recipe",
                "replay",
                "recipe.yaml",
                "--param",
                f"{encoded_name}=parameter-password",
            ]
        )
    )

    assert redacted
    assert shlex.split(command)[-1] == f"{encoded_name}=REPLACE_ME"
    assert "parameter-password" not in command


def test_rerun_redaction_preserves_positional_arguments_after_separator() -> None:
    arguments = ["browser-pilot", "recipe", "replay", "--", "--url=recipe.yaml"]

    command, redacted = _redact_rerun_command(shlex.join(arguments))

    assert not redacted
    assert shlex.split(command) == arguments


def test_rerun_redaction_uses_shell_safe_template_for_invalid_command() -> None:
    command, redacted = _redact_rerun_command(
        "browser-pilot recipe replay recipe.yaml --param 'password=malformed-secret"
    )

    assert redacted
    assert shlex.split(command) == ["browser-pilot", "recipe", "replay", "REPLACE_ME"]


def test_suggested_rerun_preserves_execution_options() -> None:
    command = _suggest_rerun_command(
        recipe_path=Path("recipe with spaces.yaml"),
        out=Path("results directory"),
        url="https://example.test/items?region=west",
        headed=True,
        output_file=Path("exports/items list.csv"),
        session="signed-in",
        storage_state_file=None,
        profile=Path("browser profile"),
        params={"region": "north west"},
        review=True,
        page_change_report_dir=Path("page changes"),
    )

    assert shlex.split(command) == [
        "browser-pilot",
        "recipe",
        "replay",
        "recipe with spaces.yaml",
        "--out",
        "results directory",
        "--url",
        "https://example.test/items?region=west",
        "--session",
        "signed-in",
        "--profile",
        "browser profile",
        "--param",
        "region=north west",
        "--export",
        "exports/items list.csv",
        "--headed",
        "--review",
        "--page-change-report-dir",
        "page changes",
    ]


def test_legacy_record_with_missing_fields_is_accepted() -> None:
    summary = build_run_summary(
        {
            "id": "legacy-7",
            "name": "旧配方",
            "started": "yesterday",
            "ended_at": "today",
            "title": "旧页面",
            "page_url": "file:///tmp/page.html",
            "recipe_file": "recipe.yaml",
            "steps": ["1. Navigated to local file", "2. Extracted 3 rows"],
        }
    )

    assert summary.run_id == "legacy-7"
    assert summary.recipe == "旧配方"
    assert summary.started_at == "yesterday"
    assert summary.finished_at == "today"
    assert summary.page_title == "旧页面"
    assert summary.url == "file:///tmp/page.html"
    assert summary.recipe_path == "recipe.yaml"
    assert [step.number for step in summary.steps] == [1, 2]
    assert all(step.status == "success" for step in summary.steps)
    assert summary.failure is None
    assert summary.extractions == []


def test_extraction_summary_can_be_built_from_stats_and_artifacts_without_rows() -> None:
    summary = build_run_summary(
        {
            "status": "success",
            "extraction_stats": {
                "搜索结果": {
                    "rows_extracted": 4,
                    "rows_skipped": 2,
                    "pages_visited": 3,
                }
            },
            "artifacts": ["搜索结果.csv", "搜索结果-final.png", "report.md"],
        }
    )

    assert len(summary.extractions) == 1
    extraction = summary.extractions[0]
    assert extraction.name == "搜索结果"
    assert extraction.row_count == extraction.rows_extracted == 4
    assert extraction.rows_skipped == 2
    assert extraction.pages_visited == 3
    assert extraction.artifacts == ["搜索结果.csv", "搜索结果-final.png"]


def test_serialized_extractions_keep_only_metric_fields_in_stats_and_counts() -> None:
    summary = build_run_summary(
        {
            "extractions": [
                {
                    "name": "orders",
                    "row_count": 2,
                    "rows_extracted": 2,
                    "stats": {
                        "rows_seen": 3,
                        "rows_extracted": 2,
                        "name": "not a metric",
                        "artifacts": ["not-a-metric.csv"],
                    },
                    "counts": {
                        "extracted": 2,
                        "skipped": 1,
                        "name": "not a count",
                    },
                    "artifacts": ["orders.csv"],
                }
            ]
        }
    )

    extraction = summary.extractions[0]
    assert extraction.stats == {"rows_extracted": 2, "rows_seen": 3}
    assert extraction.counts == {"extracted": 2, "skipped": 1}
    assert extraction.artifacts == ["orders.csv"]


def test_markdown_json_and_file_rendering_preserve_chinese(tmp_path: Path) -> None:
    record = {
        "run_id": "中文-id",
        "recipe": "商品清单",
        "status": "success",
        "page_title": "商品页",
        "url": "https://example.test/商品",
        "steps": [
            {
                "step": 1,
                "action": "assert",
                "status": "success",
                "result": "页面标题包含商品",
            }
        ],
        "extracted": {"商品": [{"名称": "茶"}]},
    }

    markdown = render_run_summary(record)
    json_text = render_run_summary(record, "json")
    markdown_path = write_run_summary(record, tmp_path / "summary.md")
    json_path = write_run_summary(record, tmp_path / "summary.json")

    assert "商品清单" in markdown
    assert "页面标题包含商品" in markdown
    assert "商品清单" in json_text
    assert json.loads(json_text)["extractions"][0]["row_count"] == 1
    assert markdown_path.read_text(encoding="utf-8") == markdown
    assert json.loads(json_path.read_text(encoding="utf-8"))["run_id"] == "中文-id"
