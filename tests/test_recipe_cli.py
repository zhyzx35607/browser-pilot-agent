import builtins
import json
import sys
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import unquote, urlparse

import pytest
import yaml
from playwright.sync_api import sync_playwright

from browser_pilot.cli import (
    _print_recipe_run_summary,
    _print_run_history_detail,
    main,
)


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


def test_recipe_validate_rejects_fill_with_missing_or_ambiguous_target(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    invalid_fill_configs = [
        {"label": "姓名", "selector": "#name", "value": "陈安"},
        {"value": "陈安"},
    ]

    for index, fill_config in enumerate(invalid_fill_configs):
        recipe_path = tmp_path / f"invalid-target-{index}.yaml"
        recipe_path.write_text(
            yaml.safe_dump(
                {"name": "invalid-target", "steps": [{"fill": fill_config}]}
            ),
            encoding="utf-8",
        )

        assert run_cli(
            monkeypatch, "recipe", "validate", str(recipe_path)
        ) == 2
        assert "必须且只能配置 'label' 或 'selector' 之一" in capsys.readouterr().err


def test_recipe_validate_rejects_invalid_upload_configuration(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    invalid_upload_configs = [
        {"files": "attachment.txt"},
        {"selector": "#attachment"},
        {"label": "附件", "selector": "#attachment", "files": "attachment.txt"},
        {"selector": "#attachment", "files": []},
        {"selector": "#attachment", "files": ["attachment.txt", 1]},
        {"selector": "#attachment", "files": None},
        {"selector": "#attachment", "files": ""},
        {"selector": "#attachment", "files": [""]},
        {"selector": "#attachment", "files": True},
    ]

    for index, upload_config in enumerate(invalid_upload_configs):
        recipe_path = tmp_path / f"invalid-upload-{index}.yaml"
        recipe_path.write_text(
            yaml.safe_dump(
                {"name": "invalid-upload", "steps": [{"upload": upload_config}]}
            ),
            encoding="utf-8",
        )

        assert run_cli(
            monkeypatch, "recipe", "validate", str(recipe_path)
        ) == 2
        error = capsys.readouterr().err
        if index in {0, 2}:
            assert "必须且只能配置 'label' 或 'selector' 之一" in error
        else:
            assert "upload 的 'files' 必须是非空路径字符串或非空字符串列表" in error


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
                            "value": "{{param:query}}:{{param:region}}",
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
        "--var",
        "query=discarded",
        "--var",
        "query=blue=green",
        "--param",
        "region=us",
        "--out",
        str(output_dir),
    ) == 0

    extracted = json.loads((output_dir / "query-value.json").read_text(encoding="utf-8"))
    assert extracted == [{"text": "blue=green:us"}]
    assert (output_dir / "report.md").is_file()
    output = capsys.readouterr().out
    assert "第 1 步（导航）" in output
    assert "第 2 步（填写）" in output
    assert "第 5 步（提取）" in output
    assert "Navigated to " not in output


def test_recipe_run_summary_prints_completed_download_details(
    tmp_path: Path, capsys
) -> None:
    downloaded_file = tmp_path / "report.csv"
    downloaded_file.write_text("id\n1\n", encoding="utf-8")

    _print_recipe_run_summary(
        {
            "recipe": "orders",
            "steps": [],
            "downloads": [
                {
                    "filename": "report.csv",
                    "path": str(downloaded_file),
                    "bytes": 5,
                    "status": "completed",
                }
            ],
            "download_status": "completed",
        }
    )

    output = capsys.readouterr().out
    assert "下载状态：已完成" in output
    assert f"下载文件：report.csv（5 字节），保存至 {downloaded_file.resolve()}" in output


def test_history_detail_prints_resolved_downloads_and_failure_count(
    tmp_path: Path, capsys
) -> None:
    record_path = tmp_path / "history" / "run-1" / "run.json"
    record_path.parent.mkdir(parents=True)
    (record_path.parent / "report.csv").write_text("id\n1\n", encoding="utf-8")

    _print_run_history_detail(
        {
            "run_id": "run-1",
            "recipe": "orders",
            "status": "success",
            "downloads": [
                {
                    "filename": "report.csv",
                    "path": "report.csv",
                    "bytes": 5,
                    "status": "completed",
                }
            ],
            "download_failures": [
                {"filename": "failed.csv", "error": "secret URL and token"}
            ],
            "download_status": "partial",
        },
        "run-1",
        record_path=record_path,
    )

    output = capsys.readouterr().out
    assert "下载状态：部分完成" in output
    assert (
        f"下载文件：report.csv（5 字节），保存至 "
        f"{(record_path.parent / 'report.csv').resolve()}"
    ) in output
    assert "下载失败数：1" in output
    assert "secret URL and token" not in output


def test_recipe_history_exports_script_for_recorded_recipe(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    profile = tmp_path / "profile"
    recipe_path = tmp_path / "saved-recipe.yaml"
    recipe_path.write_text(
        yaml.safe_dump(
            {
                "name": "saved-recipe",
                "steps": [
                    {"navigate": {"url": "https://changed.test/form"}},
                    {"fill": {"selector": "#name", "value": "Changed"}},
                ],
            }
        ),
        encoding="utf-8",
    )
    record_directory = profile / "run_history" / "run-1"
    record_directory.mkdir(parents=True)
    (record_directory / "run.json").write_text(
        json.dumps(
            {
                "run_id": "run-1",
                "recipe": "saved-recipe",
                "recipe_path": str(recipe_path),
                "executed_recipe": {
                    "name": "saved-recipe",
                    "steps": [
                        {"navigate": {"url": "https://example.test/form"}},
                        {"fill": {"selector": "#name", "value": "Lin"}},
                    ],
                },
                "status": "success",
                "steps": [
                    {"step": 1, "action": "navigate", "status": "success"},
                    {"step": 2, "action": "fill", "status": "success"},
                ],
            }
        ),
        encoding="utf-8",
    )
    script_path = tmp_path / "saved-run.py"

    assert run_cli(
        monkeypatch,
        "recipe",
        "history",
        "script",
        "run-1",
        "--profile",
        str(profile),
        "--out",
        str(script_path),
    ) == 0

    assert "已导出 Playwright 脚本" in capsys.readouterr().out
    script = script_path.read_text(encoding="utf-8")
    assert "https://example.test/form" in script
    assert "page.locator('#name').fill(" in script
    assert "'Lin'" in script
    assert "https://changed.test/form" not in script
    assert "'Changed'" not in script


def test_recipe_history_script_prefers_saved_recipe_template(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    profile = tmp_path / "profile"
    record_directory = profile / "run_history" / "run-template"
    record_directory.mkdir(parents=True)
    (record_directory / "run.json").write_text(
        json.dumps(
            {
                "run_id": "run-template",
                "recipe": "lookup",
                "recipe_template": {
                    "name": "lookup",
                    "steps": [
                        {"navigate": {"url": "https://template.test/form"}},
                        {"fill": {"selector": "#template", "value": "{{param:query}}"}},
                    ],
                },
                "executed_recipe": {
                    "name": "lookup",
                    "steps": [
                        {"navigate": {"url": "https://executed.test/form"}},
                        {"fill": {"selector": "#executed", "value": "Executed"}},
                    ],
                },
            }
        ),
        encoding="utf-8",
    )
    script_path = tmp_path / "run-template.py"

    assert run_cli(
        monkeypatch,
        "recipe",
        "history",
        "script",
        "run-template",
        "--profile",
        str(profile),
        "--out",
        str(script_path),
    ) == 0

    assert "已导出 Playwright 脚本" in capsys.readouterr().out
    script = script_path.read_text(encoding="utf-8")
    assert "https://template.test/form" in script
    assert "page.locator('#template').fill(" in script
    assert "{{param:query}}" in script
    assert "--var" in script
    assert "https://executed.test/form" not in script
    assert "#executed" not in script
    assert "'Executed'" not in script


def test_recipe_history_script_rejects_legacy_record_without_snapshot(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    profile = tmp_path / "profile"
    recipe_path = tmp_path / "saved-recipe.yaml"
    recipe_path.write_text(
        yaml.safe_dump(
            {
                "name": "saved-recipe",
                "steps": [{"navigate": {"url": "https://changed.test/form"}}],
            }
        ),
        encoding="utf-8",
    )
    record_directory = profile / "run_history" / "run-legacy"
    record_directory.mkdir(parents=True)
    (record_directory / "run.json").write_text(
        json.dumps(
            {
                "run_id": "run-legacy",
                "recipe": "saved-recipe",
                "recipe_path": str(recipe_path),
                "status": "success",
                "steps": [],
            }
        ),
        encoding="utf-8",
    )

    assert run_cli(
        monkeypatch,
        "recipe",
        "history",
        "script",
        "run-legacy",
        "--profile",
        str(profile),
    ) == 2

    error = capsys.readouterr().err
    assert "未保存配方模板或已执行的配方快照" in error
    assert "旧版运行记录不支持此操作" in error


def test_bare_run_prints_run_record_and_archives_profile_history(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    page = tmp_path / "bare-run.html"
    page.write_text("<main>Saved run</main>", encoding="utf-8")
    recipe_path = tmp_path / "bare-run.yaml"
    recipe_path.write_text(
        yaml.safe_dump(
            {
                "name": "bare-run",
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
        "run",
        str(recipe_path),
        "--out",
        str(output_dir),
        "--profile",
        str(profile),
    ) == 0

    output = capsys.readouterr().out
    run_id_prefix = "运行记录 ID："
    run_record_prefix = "运行记录："
    run_id = next(
        line.removeprefix(run_id_prefix)
        for line in output.splitlines()
        if line.startswith(run_id_prefix)
    )
    run_record = Path(
        next(
            line.removeprefix(run_record_prefix)
            for line in output.splitlines()
            if line.startswith(run_record_prefix)
        )
    )
    assert run_record == output_dir / "runs" / run_id / "run.json"
    assert run_record.is_file()
    assert (profile / "run_history" / run_id / "run.json").is_file()
    assert json.loads(run_record.read_text(encoding="utf-8"))["run_id"] == run_id


def test_bare_run_failure_prints_run_record_metadata(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    page = tmp_path / "bare-run-failure.html"
    page.write_text("<main>Ready</main>", encoding="utf-8")
    recipe_path = tmp_path / "bare-run-failure.yaml"
    recipe_path.write_text(
        yaml.safe_dump(
            {
                "name": "bare-run-failure",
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
        "run",
        str(recipe_path),
        "--out",
        str(output_dir),
    ) == 2

    error_output = capsys.readouterr().err
    run_id_prefix = "运行记录 ID："
    run_record_prefix = "运行记录："
    run_id = next(
        line.removeprefix(run_id_prefix)
        for line in error_output.splitlines()
        if line.startswith(run_id_prefix)
    )
    run_record = Path(
        next(
            line.removeprefix(run_record_prefix)
            for line in error_output.splitlines()
            if line.startswith(run_record_prefix)
        )
    )
    assert "配方执行失败：bare-run-failure" in error_output
    assert run_record == output_dir / "runs" / run_id / "run.json"
    assert run_record.is_file()
    assert json.loads(run_record.read_text(encoding="utf-8"))["run_id"] == run_id


def test_recipe_replay_fills_by_label_and_selector_and_reviews_without_submitting(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    page_file = tmp_path / "review-form.html"
    page_file.write_text(
        "<title>Recipe completed</title>"
        "<form onsubmit=\"document.querySelector('#submission').textContent = 'submitted'; "
        "return false;\">"
        "<label for='name'>姓名</label><input id='name'>"
        "<label for='reference'>编号</label><input id='reference'>"
        "<button type='submit'>提交</button></form>"
        "<p id='submission'>not submitted</p>",
        encoding="utf-8",
    )
    recipe_path = tmp_path / "review-form.yaml"
    recipe_path.write_text(
        yaml.safe_dump(
            {
                "name": "review-form",
                "steps": [
                    {"navigate": {"url": page_file.as_uri()}},
                    {"fill": {"label": "姓名", "value": "陈安"}},
                    {"fill": {"selector": "#reference", "value": "A-17"}},
                    {"assert": {"selector": "#name", "value": "陈安"}},
                    {"assert": {"selector": "#reference", "value": "A-17"}},
                ],
            }
        ),
        encoding="utf-8",
    )

    launch_headless_options: list[bool] = []
    browsers = []
    page_change_report_dir = tmp_path / "page-change-report"

    class ChromiumProxy:
        def __init__(self, chromium) -> None:
            self.chromium = chromium

        def launch(self, *, headless: bool):
            launch_headless_options.append(headless)
            browser = self.chromium.launch(headless=True)
            browsers.append(browser)
            return browser

    @contextmanager
    def headless_playwright_for_test():
        with sync_playwright() as playwright:
            yield type(
                "PlaywrightProxy",
                (),
                {"chromium": ChromiumProxy(playwright.chromium)},
            )()

    def inspect_review_page() -> str:
        browser = browsers[0]
        page = browser.contexts[0].pages[0]
        report = json.loads(
            (page_change_report_dir / "report.json").read_text(encoding="utf-8")
        )
        assert report["after"]["title"] == "Recipe completed"
        assert "not submitted" in report["after"]["text_summary"]
        assert browser.is_connected()
        assert page.locator("#name").input_value() == "陈安"
        assert page.locator("#reference").input_value() == "A-17"
        assert page.locator("#submission").inner_text() == "not submitted"
        page.evaluate(
            "() => { document.title = 'Manually changed'; "
            "document.querySelector('#submission').textContent = 'manual edit'; }"
        )
        return ""

    monkeypatch.setattr(
        "browser_pilot.runner.sync_playwright", headless_playwright_for_test
    )
    monkeypatch.setattr(builtins, "input", inspect_review_page)

    assert run_cli(
        monkeypatch,
        "recipe",
        "replay",
        str(recipe_path),
        "--out",
        str(tmp_path / "review-run"),
        "--page-change-report-dir",
        str(page_change_report_dir),
        "--review",
    ) == 0

    assert launch_headless_options == [False]
    assert not browsers[0].is_connected()
    assert "按 Enter 键继续" in capsys.readouterr().out


def test_recipe_replay_uploads_files_relative_to_recipe_directory(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    page_file = tmp_path / "upload-form.html"
    page_file.write_text(
        "<label for='attachments'>附件</label>"
        "<input id='attachments' type='file' multiple>"
        "<label for='backup'>附件备份</label><input id='backup' type='file'>"
        "<p id='uploaded'></p>"
        "<script>document.querySelector('#attachments').addEventListener('change', (event) => {"
        "document.querySelector('#uploaded').textContent = "
        "Array.from(event.target.files, (file) => file.name).join(','); });</script>",
        encoding="utf-8",
    )
    (tmp_path / "first.txt").write_text("first", encoding="utf-8")
    (tmp_path / "second.txt").write_text("second", encoding="utf-8")
    recipe_path = tmp_path / "upload.yaml"
    recipe_path.write_text(
        yaml.safe_dump(
            {
                "name": "upload",
                "steps": [
                    {"navigate": {"url": page_file.as_uri()}},
                    {"upload": {"label": "附件", "files": ["first.txt", "second.txt"]}},
                    {"assert": {"selector": "#uploaded", "text": "first.txt,second.txt"}},
                ],
            }
        ),
        encoding="utf-8",
    )
    output_dir = tmp_path / "run"
    monkeypatch.chdir(tmp_path.parent)

    assert run_cli(
        monkeypatch,
        "recipe",
        "replay",
        str(recipe_path),
        "--out",
        str(output_dir),
    ) == 0

    output = capsys.readouterr().out
    assert (
        "第 2 步（上传文件）：已将 2 个文件交给文件控件 label '附件'；尚未确认网站接收"
        in output
    )
    run_records = list((output_dir / "runs").glob("*/run.json"))
    assert len(run_records) == 1
    run_record = json.loads(run_records[0].read_text(encoding="utf-8"))
    assert run_record["steps"][1]["action"] == "upload"
    assert run_record["steps"][1]["status"] == "success"
    assert run_record["steps"][1]["result"] == (
        "Delivered 2 file(s) to label '附件'; website receipt not confirmed"
    )


@pytest.mark.parametrize(
    ("upload_config", "expected_error", "suggestion"),
    [
        ({"selector": "#attachments", "files": "missing.txt"},
         "文件不存在或不是普通文件", "相对路径以配方目录为基准"),
        ({"selector": "#attachments", "files": "."},
         "文件不存在或不是普通文件", "不能指定目录或通配符"),
        ({"selector": "#attachments", "files": "*.txt"},
         "文件不存在或不是普通文件", "不能指定目录或通配符"),
        ({"selector": "#missing", "files": "first.txt"},
         "未找到文件控件 #missing", "wait-for"),
        ({"selector": "#text", "files": "first.txt"},
         "不是可用的唯一文件控件", '<input type="file">'),
        ({"selector": "input[type=file]", "files": "first.txt"},
         "不是可用的唯一文件控件", "只匹配一个"),
        ({"selector": "#single", "files": ["first.txt", "second.txt"]},
         "不支持多个文件", "带 multiple 属性"),
    ],
)
def test_recipe_upload_failures_offer_actionable_chinese_help(
    tmp_path: Path, monkeypatch, capsys, upload_config, expected_error, suggestion
) -> None:
    page_file = tmp_path / "upload.html"
    page_file.write_text(
        "<input id='attachments' type='file' multiple>"
        "<input id='single' type='file'><input id='text' type='text'>",
        encoding="utf-8",
    )
    for filename in ("first.txt", "second.txt"):
        (tmp_path / filename).write_text("synthetic attachment", encoding="utf-8")
    recipe_path = tmp_path / "upload.yaml"
    recipe_path.write_text(
        yaml.safe_dump({"steps": [
            {"navigate": {"url": page_file.as_uri()}},
            {"upload": {"timeout": 200, **upload_config}},
        ]}),
        encoding="utf-8",
    )
    output_dir = tmp_path / "run"

    assert run_cli(
        monkeypatch, "recipe", "replay", str(recipe_path), "--out", str(output_dir)
    ) == 2

    error = capsys.readouterr().err
    assert expected_error in error
    assert suggestion in error
    record_path = next((output_dir / "runs").glob("*/run.json"))
    record = json.loads(record_path.read_text(encoding="utf-8"))
    assert record["steps"][1]["status"] == "failed"
    assert record["steps"][1]["error"] in error


@pytest.mark.parametrize("recipe_command", ["run", "replay"])
def test_recipe_run_help_explains_review_mode_and_variable_alias_in_chinese(
    monkeypatch, capsys, recipe_command
) -> None:
    try:
        run_cli(monkeypatch, "recipe", recipe_command, "--help")
    except SystemExit as exc:
        assert exc.code == 0
    else:
        raise AssertionError("--help should exit after printing help")

    help_text = capsys.readouterr().out
    assert "--review" in help_text
    assert "按 Enter 退出" in help_text
    assert "不会自动提交" in help_text
    assert help_text.index("--var") < help_text.index("--param")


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
    replay_lines = replay_output.splitlines()
    run_id_prefix = "运行记录 ID："
    run_record_prefix = "运行记录："
    run_id = next(
        line.removeprefix(run_id_prefix)
        for line in replay_lines
        if line.startswith(run_id_prefix)
    )
    run_record = Path(
        next(
            line.removeprefix(run_record_prefix)
            for line in replay_lines
            if line.startswith(run_record_prefix)
        )
    )
    assert sum(line.startswith(run_id_prefix) for line in replay_lines) == 1
    assert sum(line.startswith(run_record_prefix) for line in replay_lines) == 1
    assert sum(line.startswith("执行报告：") for line in replay_lines) == 1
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


def test_recipe_missing_variable_fails_before_browser_launch(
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

    def unexpected_browser_launch():
        pytest.fail("缺少变量时不应启动浏览器")

    monkeypatch.setattr(
        "browser_pilot.runner.sync_playwright", unexpected_browser_launch
    )

    assert run_cli(
        monkeypatch, "recipe", "replay", str(recipe_path), "--out", str(output_dir)
    ) == 2

    error_output = capsys.readouterr().err
    assert "失败步骤：第 2 步（填写）" in error_output
    assert "失败目标：#query" in error_output
    assert "第 2 步需要变量 'query'" in error_output
    assert "--var query=值" in error_output
    assert not (output_dir / "failure.report.md").exists()
    assert not (output_dir / "failure.png").exists()
    run_records = list((output_dir / "runs").glob("*/run.json"))
    assert len(run_records) == 1
    run_record = json.loads(run_records[0].read_text(encoding="utf-8"))
    assert run_record["status"] == "failed"
    assert run_record["failure_step"] == 2
    assert run_record["failure_action"] == "fill"
    assert run_record["failure_target"] == "#query"
    assert [step["status"] for step in run_record["steps"]] == [
        "pending",
        "failed",
    ]
    assert run_record["steps"][1]["action"] == "fill"
    assert run_record["steps"][1]["target"] == "#query"
    assert all("screenshot" not in step for step in run_record["steps"])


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
