import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from browser_pilot import cli
from browser_pilot.visual_compare import command


def _mock_browser(monkeypatch, *, navigation_error: str | None = None) -> list[str]:
    navigated_urls: list[str] = []

    class FakePage:
        def goto(self, url: str, **options: object) -> SimpleNamespace:
            navigated_urls.append(url)
            if navigation_error is not None:
                raise command.PlaywrightError(navigation_error)
            return SimpleNamespace(status=200)

        def screenshot(self, *, path: str, **options: object) -> None:
            Image.new("RGB", (2, 2), "white").save(path)

        def title(self) -> str:
            return ""

        def close(self) -> None:
            pass

    class FakeContext:
        def new_page(self) -> FakePage:
            return FakePage()

        def close(self) -> None:
            pass

    class FakePlaywright:
        def __enter__(self) -> object:
            return object()

        def __exit__(self, *args: object) -> None:
            pass

    monkeypatch.setattr(command, "sync_playwright", lambda: FakePlaywright())
    monkeypatch.setattr(command, "open_browser_session", lambda *args, **kwargs: FakeContext())
    return navigated_urls


def test_visual_commands_parse_chinese_options() -> None:
    baseline = cli.build_parser().parse_args(
        ["visual-baseline", "https://example.test", "--out", "base", "--update", "--first-screen"]
    )
    compare = cli.build_parser().parse_args(
        ["visual-compare", "base", "--out", "report", "--url", "https://v2.example.test"]
    )

    assert baseline.command == "visual-baseline"
    assert baseline.update is True and baseline.full_page is False
    assert baseline.desktop == (1440, 900) and baseline.mobile == (390, 844)
    assert compare.command == "visual-compare"
    assert compare.baseline == Path("base")
    assert compare.url == "https://v2.example.test"


def test_existing_baseline_is_preserved_without_explicit_update(tmp_path: Path) -> None:
    manifest = tmp_path / "baseline.json"
    original = '{"url": "https://example.test", "unchanged": true}\n'
    manifest.write_text(original, encoding="utf-8")

    with pytest.raises(FileExistsError, match="--update"):
        command.save_visual_baseline("https://changed.example.test", out=tmp_path)

    assert manifest.read_text(encoding="utf-8") == original


def test_visual_commands_call_capture_api_and_report_paths(monkeypatch, tmp_path: Path, capsys) -> None:
    captured: list[tuple[str, dict[str, object]]] = []
    report = tmp_path / "report.html"

    def save(url: str, **options: object) -> dict[str, object]:
        captured.append((url, options))
        return {"baseline": tmp_path}

    def compare(baseline: Path, **options: object) -> dict[str, object]:
        captured.append((str(baseline), options))
        return {"report": report}

    monkeypatch.setattr(command, "save_visual_baseline", save)
    monkeypatch.setattr(command, "run_visual_compare", compare)
    monkeypatch.setattr(
        "sys.argv",
        ["browser-pilot", "visual-baseline", "https://example.test", "--out", str(tmp_path), "--update"],
    )
    assert cli.main() == 0
    assert captured[0][0] == "https://example.test"
    assert captured[0][1]["update"] is True

    monkeypatch.setattr(
        "sys.argv",
        ["browser-pilot", "visual-compare", str(tmp_path), "--out", str(tmp_path / "result")],
    )
    assert cli.main() == 0
    assert captured[1][0] == str(tmp_path)
    assert f"视觉对比报告：{report}" in capsys.readouterr().out


def test_baseline_manifest_redacts_url_secrets(monkeypatch, tmp_path: Path) -> None:
    sensitive_url = "https://user:password@example.test/private?token=secret#section"
    navigated_urls = _mock_browser(monkeypatch)

    result = command.save_visual_baseline(
        sensitive_url,
        out=tmp_path,
        desktop=(2, 2),
        mobile=(2, 2),
    )

    manifest_text = result["manifest"].read_text(encoding="utf-8")
    manifest = json.loads(manifest_text)
    assert manifest["url"] == "https://example.test/private"
    assert manifest["requires_explicit_url"] is True
    assert "user" not in manifest_text
    assert "password" not in manifest_text
    assert "token" not in manifest_text
    assert "secret" not in manifest_text
    assert navigated_urls == [sensitive_url, sensitive_url]


def test_compare_requires_url_when_baseline_url_was_redacted(tmp_path: Path) -> None:
    baseline_dir = tmp_path / "baseline"
    baseline_dir.mkdir()
    (baseline_dir / "baseline.json").write_text(
        json.dumps({"url": "https://example.test/private", "requires_explicit_url": True}),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="请使用 --url"):
        command.run_visual_compare(baseline_dir, out=tmp_path / "result")


def test_compare_detects_legacy_manifest_url_secrets(tmp_path: Path) -> None:
    baseline_dir = tmp_path / "baseline"
    baseline_dir.mkdir()
    (baseline_dir / "baseline.json").write_text(
        json.dumps({"url": "https://user:password@example.test/private?token=secret#section"}),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="请使用 --url"):
        command.run_visual_compare(baseline_dir, out=tmp_path / "result")


@pytest.mark.parametrize(
    "url",
    [
        "https//user:password@example.test/private?token=secret",
        "https:/user:password@example.test/private?token=secret",
        "not a valid URL with secret-token",
        "https://example.test:invalid/private?token=secret",
    ],
)
def test_malformed_urls_are_hidden_and_require_explicit_override(url: str) -> None:
    assert command.sanitize_url(url) == "（网址已隐藏）"
    assert command.url_requires_explicit_override(url)


def test_ipv6_url_sanitization_preserves_host_and_port() -> None:
    assert command.sanitize_url("https://user:password@[2001:db8::1]:8443/path?q=secret") == (
        "https://[2001:db8::1]:8443/path"
    )


def test_compare_manifest_and_report_redact_override_url(monkeypatch, tmp_path: Path) -> None:
    sensitive_url = "https://user:password@example.test/private?token=secret#section"
    baseline_dir = tmp_path / "baseline"
    (baseline_dir / "images").mkdir(parents=True)
    for name in ("desktop", "mobile"):
        Image.new("RGB", (2, 2), "white").save(baseline_dir / "images" / f"{name}.png")
    (baseline_dir / "baseline.json").write_text(
        json.dumps(
            {
                "url": "https://example.test/private",
                "requires_explicit_url": True,
                "viewports": {
                    name: {"viewport": [2, 2], "image": f"images/{name}.png"}
                    for name in ("desktop", "mobile")
                },
            }
        ),
        encoding="utf-8",
    )
    _mock_browser(monkeypatch)

    result = command.run_visual_compare(
        baseline_dir,
        out=tmp_path / "result",
        url=sensitive_url,
    )

    manifest_text = result["manifest"].read_text(encoding="utf-8")
    report_text = result["report"].read_text(encoding="utf-8")
    assert json.loads(manifest_text)["url"] == "https://example.test/private"
    assert "user" not in manifest_text + report_text
    assert "password" not in manifest_text + report_text
    assert "token" not in manifest_text + report_text
    assert "secret" not in manifest_text + report_text


def test_browser_errors_do_not_echo_sensitive_url_or_playwright_message(
    monkeypatch, tmp_path: Path
) -> None:
    sensitive_url = "https://user:password@example.test/private?token=secret#section"
    navigation_error = f"failed to navigate to {sensitive_url}"
    _mock_browser(monkeypatch, navigation_error=navigation_error)

    with pytest.raises(RuntimeError) as error:
        command.save_visual_baseline(sensitive_url, out=tmp_path)

    message = str(error.value)
    assert "https://example.test/private" in message
    assert "user" not in message
    assert "password" not in message
    assert "token" not in message
    assert "secret" not in message
    assert "failed to navigate" not in message
