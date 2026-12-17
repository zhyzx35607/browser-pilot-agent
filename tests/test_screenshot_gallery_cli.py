from pathlib import Path

import pytest

from browser_pilot import cli
from browser_pilot.screenshot_gallery.report import write_gallery


def test_screenshots_help_lists_gallery_options(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as error:
        cli.build_parser().parse_args(["screenshots", "--help"])

    assert error.value.code == 0
    help_text = capsys.readouterr().out
    assert "--desktop 宽x高" in help_text
    assert "--mobile 宽x高" in help_text
    assert "--out" in help_text
    assert "--launch" in help_text


def test_screenshots_parser_validates_viewports(capsys: pytest.CaptureFixture[str]) -> None:
    args = cli.build_parser().parse_args(
        ["screenshots", "urls.txt", "--desktop", "1600x1000", "--mobile", "390x844"]
    )
    assert args.desktop == (1600, 1000)
    assert args.mobile == (390, 844)

    with pytest.raises(SystemExit) as error:
        cli.build_parser().parse_args(["screenshots", "urls.txt", "--desktop", "0x900"])

    assert error.value.code == 2
    assert "视口宽度和高度须为正整数" in capsys.readouterr().err


def test_gallery_report_renders_success_and_failure(tmp_path: Path) -> None:
    report = write_gallery(
        [
            {
                "url": 'https://example.test/page?a=1&b="two"',
                "title": "<示例 & 页面>",
                "viewports": [
                    {
                        "name": "desktop",
                        "viewport": (1440, 900),
                        "captured_at": "2026-12-17T00:00:00+00:00",
                        "ok": True,
                        "screenshot": "0001-desktop.png",
                        "error": "",
                        "detail": "",
                    },
                    {
                        "name": "mobile",
                        "viewport": (390, 844),
                        "captured_at": "2026-12-17T00:00:00+00:00",
                        "ok": False,
                        "screenshot": "",
                        "error": "HTTP 503",
                        "detail": "<connection refused>",
                    },
                ],
            }
        ],
        tmp_path / "gallery" / "index.html",
    )

    html = report.read_text(encoding="utf-8")
    assert "1 个页面 · 1 张截图 · 1 次失败" in html
    assert "<h2>&lt;示例 &amp; 页面&gt;</h2>" in html
    assert 'href="https://example.test/page?a=1&amp;b=&quot;two&quot;"' in html
    assert 'src="images/0001-desktop.png"' in html
    assert "无法拍摄此页面：HTTP 503" in html
    assert "&lt;connection refused&gt;" in html
