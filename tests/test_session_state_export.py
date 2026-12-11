from __future__ import annotations

import json
import stat
from pathlib import Path

import pytest

from browser_pilot.cli import build_parser
from browser_pilot.session_state_export import (
    load_storage_state,
    save_storage_state,
    storage_state_domains,
)


def test_storage_state_export_writes_playwright_json_and_reports_domains(
    tmp_path: Path,
) -> None:
    storage_state = {
        "cookies": [
            {
                "name": "session",
                "value": "private-value",
                "domain": "example.test",
                "path": "/",
                "expires": -1,
                "httpOnly": True,
                "secure": True,
                "sameSite": "Lax",
            }
        ],
        "origins": [
            {
                "origin": "https://app.example.test:8443",
                "localStorage": [{"name": "theme", "value": "dark"}],
            }
        ],
    }
    target = tmp_path / "登录状态.json"

    saved_path, domains = save_storage_state(storage_state, target)

    assert saved_path == target.resolve()
    assert json.loads(saved_path.read_text(encoding="utf-8")) == storage_state
    assert stat.S_IMODE(saved_path.stat().st_mode) == 0o600
    assert domains == ["app.example.test", "example.test"]
    assert storage_state_domains(storage_state) == domains
    assert load_storage_state(saved_path) == storage_state


def test_load_storage_state_rejects_invalid_json_and_shape(tmp_path: Path) -> None:
    state_file = tmp_path / "state.json"
    state_file.write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="必须是 JSON 对象"):
        load_storage_state(state_file)

    state_file.write_text('{"cookies": [], "origins": [null]}', encoding="utf-8")
    with pytest.raises(ValueError, match="origins 项格式无效"):
        load_storage_state(state_file)


@pytest.mark.parametrize(
    ("command", "arguments"),
    [
        ("run", ["task.yml"]),
        ("extract", ["task.yml", "--out", "rows.csv"]),
    ],
)
def test_run_and_extract_accept_either_session_source_but_not_both(
    command: str, arguments: list[str]
) -> None:
    parser = build_parser()

    named = parser.parse_args([command, *arguments, "--session", "工作账号"])
    state_file = parser.parse_args(
        [command, *arguments, "--storage-state", "登录状态.json"]
    )
    assert named.session == "工作账号"
    assert state_file.storage_state == Path("登录状态.json")

    with pytest.raises(SystemExit):
        parser.parse_args(
            [
                command,
                *arguments,
                "--session",
                "工作账号",
                "--storage-state",
                "登录状态.json",
            ]
        )


def test_named_recipe_accepts_either_session_source_but_not_both() -> None:
    parser = build_parser()

    named = parser.parse_args(["recipe", "run", "日报", "--session", "工作账号"])
    state_file = parser.parse_args(
        ["recipe", "run", "日报", "--storage-state", "登录状态.json"]
    )
    assert named.session == "工作账号"
    assert state_file.storage_state == Path("登录状态.json")

    with pytest.raises(SystemExit):
        parser.parse_args(
            [
                "recipe",
                "run",
                "日报",
                "--session",
                "工作账号",
                "--storage-state",
                "登录状态.json",
            ]
        )
