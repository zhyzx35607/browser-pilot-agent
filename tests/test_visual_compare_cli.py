from pathlib import Path

import pytest

from browser_pilot import cli
from browser_pilot.visual_compare import command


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
