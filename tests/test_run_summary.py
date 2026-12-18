from __future__ import annotations

import json
from pathlib import Path

from browser_pilot.run_summary import (
    build_run_summary,
    render_run_summary,
    write_run_summary,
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


def test_download_summary_resolves_archived_paths_and_hides_failure_details(
    tmp_path: Path,
) -> None:
    record_path = tmp_path / "runs" / "run-123" / "run.json"
    record_path.parent.mkdir(parents=True)
    (record_path.parent / "downloads").mkdir()
    download_path = record_path.parent / "downloads" / "orders.csv"
    download_path.write_text("id,name\n1,Tea\n", encoding="utf-8")
    record_path.write_text(
        json.dumps(
            {
                "status": "success",
                "downloads": [
                    {
                        "filename": "orders.csv",
                        "path": "downloads/orders.csv",
                        "bytes": 14,
                        "status": "completed",
                    },
                    {
                        "filename": "private.csv",
                        "path": "downloads/private.csv",
                        "status": "failed",
                        "error": "secret URL and token",
                    },
                ],
                "download_failures": [
                    {"filename": "private.csv", "error": "secret URL and token"}
                ],
                "download_status": "partial",
            }
        ),
        encoding="utf-8",
    )

    summary = build_run_summary(record_path)
    serialized = summary.to_dict()
    markdown = render_run_summary(summary)

    assert summary.status == "success"
    assert summary.download_status == "partial"
    assert summary.download_failure_count == 1
    assert summary.downloads[0].filename == "orders.csv"
    assert summary.downloads[0].path == str(download_path.resolve())
    assert summary.downloads[0].bytes == 14
    assert len(summary.downloads) == 1
    assert serialized["downloads"] == [
        {
            "filename": "orders.csv",
            "path": str(download_path.resolve()),
            "bytes": 14,
            "status": "completed",
        }
    ]
    assert "secret URL and token" not in json.dumps(serialized)
    assert "secret URL and token" not in markdown
    assert "Failed downloads: 1" in markdown


def test_legacy_failed_download_status_implies_at_least_one_failure() -> None:
    summary = build_run_summary({"status": "success", "download_status": "failed"})

    assert summary.status == "success"
    assert summary.download_status == "failed"
    assert summary.download_failure_count == 1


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
