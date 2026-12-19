from pathlib import Path
from unittest.mock import MagicMock, Mock

import pytest

from browser_pilot.responsive_previews import command


@pytest.fixture
def mocked_capture(monkeypatch):
    monkeypatch.delenv("BROWSER_PILOT_PROFILE", raising=False)
    open_browser = Mock(return_value=MagicMock())
    save_browser = Mock()
    capture = Mock(side_effect=lambda *args, **kwargs: {"ok": True, "title": "Example"})
    monkeypatch.setattr(command, "sync_playwright", MagicMock())
    monkeypatch.setattr(command, "open_browser_session", open_browser)
    monkeypatch.setattr(command, "save_browser_session", save_browser)
    monkeypatch.setattr(command, "_capture_page", capture)
    monkeypatch.setattr(
        command, "write_preview_book", lambda pages, destination, **options: destination
    )
    return open_browser, save_browser, capture


@pytest.mark.parametrize("url", ["http://example.test", "HTTPS://example.test/page?q=1"])
def test_direct_url_uses_profile_below_output(url: str, tmp_path: Path, mocked_capture) -> None:
    open_browser, save_browser, capture = mocked_capture
    output = tmp_path / "previews"

    result = command.run_responsive_previews(url, out=output)

    assert [call.args[1] for call in capture.call_args_list] == [url] * 3
    assert result["screenshots"] == 3
    assert result["pages"][0]["url"] == url
    assert [call.kwargs["profile"] for call in open_browser.call_args_list] == [
        output.resolve() / ".browser-profile"
    ] * 3
    assert [call.kwargs["profile"] for call in save_browser.call_args_list] == [
        output.resolve() / ".browser-profile"
    ] * 3


def test_url_file_preserves_keyword_api_and_ignores_bom_comments(
    tmp_path: Path, mocked_capture
) -> None:
    _, _, capture = mocked_capture
    url_file = tmp_path / "urls.txt"
    url_file.write_text(
        "# Comment\n\n  https://example.test/one  \n  # Another comment\nhttp://example.test/two\n",
        encoding="utf-8-sig",
    )

    result = command.run_responsive_previews(
        url_file=url_file, out=tmp_path / "previews", presets=["desktop"]
    )

    assert [call.args[1] for call in capture.call_args_list] == [
        "https://example.test/one",
        "http://example.test/two",
    ]
    assert result["screenshots"] == 2


@pytest.mark.parametrize(
    ("explicit_profile", "environment_profile", "expected_profile"),
    [
        ("explicit-profile", None, "explicit-profile"),
        (None, "environment-profile", "environment-profile"),
        ("explicit-profile", "environment-profile", "explicit-profile"),
    ],
)
def test_configured_profile_is_reused(
    explicit_profile,
    environment_profile,
    expected_profile,
    monkeypatch,
    tmp_path: Path,
    mocked_capture,
) -> None:
    open_browser, save_browser, _ = mocked_capture
    if environment_profile is not None:
        monkeypatch.setenv("BROWSER_PILOT_PROFILE", environment_profile)

    command.run_responsive_previews(
        "https://example.test",
        out=tmp_path,
        presets=["desktop"],
        profile=explicit_profile,
    )

    assert open_browser.call_args.kwargs["profile"] == expected_profile
    assert save_browser.call_args.kwargs["profile"] == expected_profile


def test_every_capture_failure_includes_viewport_dimensions(
    tmp_path: Path, mocked_capture, capsys
) -> None:
    _, _, capture = mocked_capture
    capture.side_effect = lambda *args, **kwargs: {"ok": False, "error": "HTTP 503"}

    result = command.run_responsive_previews(
        "https://example.test",
        out=tmp_path,
        presets=["mobile", "tablet", "desktop"],
        custom_viewports=["笔记本=1280x800"],
    )

    failures = [line for line in capsys.readouterr().out.splitlines() if line.startswith("采集失败")]
    assert failures == [
        f"采集失败（{label} {dimensions}）：https://example.test — HTTP 503"
        for label, dimensions in [
            ("手机", "390x844"),
            ("平板", "820x1180"),
            ("桌面", "1440x900"),
            ("笔记本", "1280x800"),
        ]
    ]
    assert result["failures"] == 4
