"""Download event persistence for recipe runs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from browser_pilot import runner


class _Download:
    def __init__(self, filename: str, content: bytes, *, fail: bool = False) -> None:
        self.suggested_filename = filename
        self.content = content
        self.fail = fail

    def save_as(self, path: str | Path) -> None:
        if self.fail:
            raise OSError("private temporary download path")
        Path(path).write_bytes(self.content)


class _Locator:
    def __init__(self, page: "_Page", selector: str) -> None:
        self.page = page
        self.selector = selector

    def click(self, **_: Any) -> None:
        for download in self.page.click_events.get(self.selector, []):
            self.page.emit("download", download)

    def is_visible(self) -> bool:
        return False


class _ExpectedDownload:
    def __init__(self, page: "_Page") -> None:
        self.page = page

    def __enter__(self) -> "_ExpectedDownload":
        return self

    def __exit__(self, exc_type: Any, *_: object) -> bool:
        if exc_type is None and not self.page.download_seen:
            raise runner.PlaywrightTimeoutError("download event timed out")
        return False


class _Page:
    url = "https://example.test/"

    def __init__(self, click_events: dict[str, list[_Download]]) -> None:
        self.click_events = click_events
        self.listeners: dict[str, list[Any]] = {}
        self.download_seen = False

    def on(self, event: str, listener: Any) -> None:
        self.listeners.setdefault(event, []).append(listener)

    def emit(self, event: str, value: Any) -> None:
        if event == "download":
            self.download_seen = True
        for listener in self.listeners.get(event, []):
            listener(value)

    def expect_download(self, *, timeout: int) -> _ExpectedDownload:
        return _ExpectedDownload(self)

    def locator(self, selector: str) -> _Locator:
        return _Locator(self, selector)

    def title(self) -> str:
        return "Downloads"


class _Context:
    def __init__(self, click_events: dict[str, list[_Download]]) -> None:
        self.click_events = click_events
        self.page_listeners: list[Any] = []

    def on(self, event: str, listener: Any) -> None:
        if event == "page":
            self.page_listeners.append(listener)

    def new_page(self) -> _Page:
        page = _Page(self.click_events)
        for listener in self.page_listeners:
            listener(page)
        return page

    def close(self) -> None:
        pass


class _Browser:
    def __init__(self, click_events: dict[str, list[_Download]]) -> None:
        self.context = _Context(click_events)

    def new_context(self, **_: Any) -> _Context:
        return self.context

    def close(self) -> None:
        pass


class _Playwright:
    def __init__(self, click_events: dict[str, list[_Download]]) -> None:
        self.chromium = self
        self.browser = _Browser(click_events)

    def launch(self, **_: Any) -> _Browser:
        return self.browser


class _PlaywrightManager:
    def __init__(self, click_events: dict[str, list[_Download]]) -> None:
        self.playwright = _Playwright(click_events)

    def __enter__(self) -> _Playwright:
        return self.playwright

    def __exit__(self, *_: object) -> None:
        pass


def _run(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    steps: list[dict[str, object]],
    click_events: dict[str, list[_Download]],
) -> tuple[dict[str, Any], Path]:
    recipe_path = tmp_path / "downloads.yaml"
    recipe_path.write_text(
        yaml.safe_dump({"name": "downloads", "steps": steps}), encoding="utf-8"
    )
    output = tmp_path / "output"
    monkeypatch.setattr(
        runner,
        "sync_playwright",
        lambda: _PlaywrightManager(click_events),
    )
    result = runner.run_recipe(recipe_path, out=output)
    return result, Path(result["run_record"])


def test_download_is_saved_and_archived_with_size_in_run_record(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    content = b"id,name\n1,Report\n"
    result, record_path = _run(
        monkeypatch,
        tmp_path,
        steps=[{"click": {"selector": "#download"}}],
        click_events={"#download": [_Download("report.csv", content)]},
    )

    runtime_download = result["downloads"][0]
    assert runtime_download["filename"] == "report.csv"
    assert runtime_download["status"] == "completed"
    assert runtime_download["bytes"] == len(content)
    assert Path(runtime_download["path"]).is_file()
    assert Path(runtime_download["path"]).read_bytes() == content

    record = json.loads(record_path.read_text(encoding="utf-8"))
    archived_download = record["downloads"][0]
    assert archived_download["filename"] == "report.csv"
    assert archived_download["status"] == "completed"
    assert archived_download["bytes"] == len(content)
    assert not Path(archived_download["path"]).is_absolute()
    archived_path = record_path.parent / archived_download["path"]
    assert archived_path.is_file()
    assert archived_path.read_bytes() == content
    assert record["download_status"] == "completed"


def test_run_without_downloads_records_empty_download_state(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    result, record_path = _run(
        monkeypatch,
        tmp_path,
        steps=[{"click": {"selector": "#ordinary"}}],
        click_events={},
    )

    assert result["downloads"] == []
    assert result["download_failures"] == []
    assert result["download_status"] == "none"
    record = json.loads(record_path.read_text(encoding="utf-8"))
    assert record["downloads"] == []
    assert record["download_failures"] == []
    assert record["download_status"] == "none"


def test_failed_download_is_never_recorded_as_completed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    result, record_path = _run(
        monkeypatch,
        tmp_path,
        steps=[{"click": {"selector": "#download"}}],
        click_events={"#download": [_Download("secret.csv", b"", fail=True)]},
    )

    assert result["downloads"] == []
    assert result["download_status"] == "failed"
    assert result["download_failures"] == [
        {
            "filename": "secret.csv",
            "status": "failed",
            "error": "download failed",
        }
    ]
    record = json.loads(record_path.read_text(encoding="utf-8"))
    assert record["status"] == "success"
    assert record["downloads"] == []
    assert record["download_status"] == "failed"
    assert record["download_failures"] == result["download_failures"]
    assert "private temporary download path" not in json.dumps(record)


def test_failed_recipe_keeps_failed_run_status_after_a_download(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    content = b"data"
    recipe_path = tmp_path / "failure.yaml"
    recipe_path.write_text(
        yaml.safe_dump(
            {
                "name": "failure",
                "steps": [
                    {"click": {"selector": "#download"}},
                    {"assert": {"selector": "#missing", "visible": True}},
                ],
            }
        ),
        encoding="utf-8",
    )
    output = tmp_path / "failure-output"
    monkeypatch.setattr(
        runner,
        "sync_playwright",
        lambda: _PlaywrightManager(
            {"#download": [_Download("report.csv", content)]}
        ),
    )

    with pytest.raises(Exception) as raised:
        runner.run_recipe(recipe_path, out=output)

    record_path = Path(raised.value.failure_record_path)
    record = json.loads(record_path.read_text(encoding="utf-8"))
    assert record["status"] == "failed"
    assert record["download_status"] == "completed"
    assert len(record["downloads"]) == 1
    assert record["downloads"][0]["status"] == "completed"


def test_expected_download_timeout_is_recorded_separately_from_recipe_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    recipe_path = tmp_path / "download-timeout.yaml"
    recipe_path.write_text(
        yaml.safe_dump(
            {
                "name": "download-timeout",
                "steps": [
                    {
                        "click": {
                            "selector": "#download",
                            "expect_download": True,
                        }
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    output = tmp_path / "download-timeout-output"
    monkeypatch.setattr(
        runner,
        "sync_playwright",
        lambda: _PlaywrightManager({}),
    )

    with pytest.raises(Exception) as raised:
        runner.run_recipe(recipe_path, out=output)

    record_path = Path(raised.value.failure_record_path)
    record = json.loads(record_path.read_text(encoding="utf-8"))
    assert record["status"] == "failed"
    assert record["recipe_status"] == "failed"
    assert record["steps"][0]["status"] == "failed"
    assert record["download_status"] == "failed"
    assert record["download_failures"] == [
        {
            "filename": None,
            "status": "failed",
            "error": "download did not start",
        }
    ]


def test_click_timeout_does_not_create_download_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def timeout_click(self: _Locator, **_: Any) -> None:
        raise runner.PlaywrightTimeoutError("locator did not become actionable")

    monkeypatch.setattr(_Locator, "click", timeout_click)
    recipe_path = tmp_path / "click-timeout.yaml"
    recipe_path.write_text(
        yaml.safe_dump(
            {
                "name": "click-timeout",
                "steps": [
                    {
                        "click": {
                            "selector": "#download",
                            "expect_download": True,
                        }
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    output = tmp_path / "click-timeout-output"
    monkeypatch.setattr(
        runner,
        "sync_playwright",
        lambda: _PlaywrightManager({}),
    )

    with pytest.raises(Exception) as raised:
        runner.run_recipe(recipe_path, out=output)

    record_path = Path(raised.value.failure_record_path)
    record = json.loads(record_path.read_text(encoding="utf-8"))
    assert record["status"] == "failed"
    assert record["recipe_status"] == "failed"
    assert record["download_status"] == "none"
    assert record["download_failures"] == []


def test_same_suggested_filename_gets_unique_saved_paths(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    first, second = b"first", b"second"
    result, record_path = _run(
        monkeypatch,
        tmp_path,
        steps=[
            {"click": {"selector": "#first"}},
            {"click": {"selector": "#second"}},
        ],
        click_events={
            "#first": [_Download("report.csv", first)],
            "#second": [_Download("report.csv", second)],
        },
    )

    paths = [Path(item["path"]) for item in result["downloads"]]
    assert len(paths) == 2
    assert paths[0] != paths[1]
    assert [path.read_bytes() for path in paths] == [first, second]

    record = json.loads(record_path.read_text(encoding="utf-8"))
    archived_paths = [record_path.parent / item["path"] for item in record["downloads"]]
    assert len({path.name for path in archived_paths}) == 2
    assert [path.read_bytes() for path in archived_paths] == [first, second]
