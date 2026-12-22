from __future__ import annotations

import runpy
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest

from browser_pilot.recipe_recorder.script import save_playwright_script


@pytest.fixture
def browser_stub(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    playwright = Mock()
    browser = playwright.chromium.launch.return_value
    context = browser.new_context.return_value
    page = context.new_page.return_value
    locators: dict[str, Mock] = {}
    page.locator.side_effect = lambda selector: locators.setdefault(selector, Mock())
    manager = MagicMock()
    manager.__enter__.return_value = playwright
    start = Mock(return_value=manager)
    module = ModuleType("playwright.sync_api")
    module.sync_playwright = start
    monkeypatch.setitem(sys.modules, "playwright.sync_api", module)
    monkeypatch.chdir(tmp_path)
    return SimpleNamespace(
        start=start, browser=browser, context=context, page=page, locators=locators
    )


def _run_script(
    monkeypatch: pytest.MonkeyPatch, script: Path, *arguments: str
) -> None:
    monkeypatch.setattr(sys, "argv", [str(script), *arguments])
    runpy.run_path(str(script), run_name="__main__")


def test_standalone_script_accepts_fresh_repeated_variables_without_rewriting_template(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, browser_stub: SimpleNamespace
) -> None:
    recipe = {
        "steps": [
            {"navigate": {"url": "https://example.test/search"}},
            {
                "fill": {
                    "selector": "#query",
                    "value": "搜索：{{param:query}} / {{param:query}}",
                }
            },
            {
                "select": {
                    "selector": "#region",
                    "value": ["fixed", "{{param:地区.code-1}}"],
                }
            },
        ]
    }
    script = save_playwright_script(recipe, tmp_path / "standalone.py")
    source = script.read_text(encoding="utf-8")
    assert "browser_pilot" not in source

    for query, region in [("机密=第一行\n第二行 ' \\", "华东"), ("", "华南")]:
        _run_script(
            monkeypatch,
            script,
            "--var",
            f"query={query}",
            "--var",
            f"地区.code-1={region}",
        )

        browser_stub.page.goto.assert_called_with(
            "https://example.test/search", wait_until="load"
        )
        browser_stub.locators["#query"].fill.assert_called_with(
            f"搜索：{query} / {query}"
        )
        browser_stub.locators["#region"].select_option.assert_called_with(
            ["fixed", region]
        )
        assert script.read_text(encoding="utf-8") == source
        assert region not in source
    assert browser_stub.start.call_count == 2
    assert browser_stub.context.close.call_count == 2
    assert browser_stub.browser.close.call_count == 2
    assert recipe["steps"][1]["fill"]["value"] == (
        "搜索：{{param:query}} / {{param:query}}"
    )


@pytest.mark.parametrize(
    "input_step",
    [
        {"fill": {"selector": "#later", "value": "{{param:missing}}"}},
        {
            "select": {
                "selector": "#later",
                "value": ["fixed", "{{param:missing}}"],
            }
        },
    ],
)
def test_missing_script_variable_is_reported_before_starting_playwright(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    browser_stub: SimpleNamespace,
    input_step: dict[str, object],
) -> None:
    script = save_playwright_script(
        [
            {"navigate": {"url": "https://example.test/form"}},
            {"fill": {"selector": "#first", "value": "{{param:provided}}"}},
            input_step,
        ],
        tmp_path / "missing.py",
    )

    with pytest.raises(SystemExit, match=r"第 3 步.*missing.*--var missing=值"):
        _run_script(monkeypatch, script, "--var", "provided=valid")

    browser_stub.start.assert_not_called()
    browser_stub.page.goto.assert_not_called()


@pytest.mark.parametrize("variable", ["missing-equals", "=value", "1name=value"])
def test_invalid_script_variable_is_rejected_before_starting_playwright(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    browser_stub: SimpleNamespace,
    variable: str,
) -> None:
    script = save_playwright_script(
        [{"fill": {"selector": "#name", "value": "constant"}}],
        tmp_path / "invalid.py",
    )

    with pytest.raises(SystemExit, match="变量格式错误.*--var 名称=值"):
        _run_script(monkeypatch, script, "--var", variable)

    browser_stub.start.assert_not_called()


def test_legacy_script_without_variables_preserves_literal_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, browser_stub: SimpleNamespace
) -> None:
    script = save_playwright_script(
        [
            {"navigate": {"url": "https://example.test/fixed"}},
            {"fill": {"selector": "#literal", "value": "保留 {{literal}} 与 ="}},
            {"fill": {"selector": "#number", "value": 0}},
            {"select": {"selector": "#multiple", "value": ["fixed", 7]}},
        ],
        tmp_path / "legacy.py",
    )

    _run_script(monkeypatch, script)

    browser_stub.start.assert_called_once_with()
    browser_stub.locators["#literal"].fill.assert_called_once_with("保留 {{literal}} 与 =")
    browser_stub.locators["#number"].fill.assert_called_once_with("0")
    browser_stub.locators["#multiple"].select_option.assert_called_once_with(
        ["fixed", "7"]
    )


def test_standalone_script_explains_variable_entry_without_starting_playwright(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    browser_stub: SimpleNamespace,
    capsys: pytest.CaptureFixture[str],
) -> None:
    script = save_playwright_script(
        [{"fill": {"selector": "#name", "value": "{{param:name}}"}}],
        tmp_path / "help.py",
    )

    with pytest.raises(SystemExit) as raised:
        _run_script(monkeypatch, script, "--help")

    assert raised.value.code == 0
    help_text = capsys.readouterr().out
    assert "--var 名称=值" in help_text
    assert "可重复传入" in help_text
    browser_stub.start.assert_not_called()
