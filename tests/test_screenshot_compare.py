from pathlib import Path

from PIL import Image

from browser_pilot.screenshot_compare import capture_screenshot, compare_screenshots


def test_local_page_screenshots_create_openable_comparison_artifacts(tmp_path: Path) -> None:
    before_page = tmp_path / "before.html"
    after_page = tmp_path / "after.html"
    before_page.write_text(
        "<style>body{margin:0}#panel{width:80px;height:80px;background:#165dd0}</style>"
        "<div id='panel'></div>",
        encoding="utf-8",
    )
    after_page.write_text(
        "<style>body{margin:0}#panel{width:80px;height:80px;background:#c03535}</style>"
        "<div id='panel'></div>",
        encoding="utf-8",
    )
    profile = tmp_path / "browser-profile"
    before = tmp_path / "before.png"
    after = tmp_path / "after.png"

    capture_screenshot(before_page.as_uri(), before, profile=profile, viewport=(160, 120))
    capture_screenshot(after_page.as_uri(), after, profile=profile, viewport=(160, 120))
    result = compare_screenshots(before, after, tmp_path / "comparison")

    assert result["changed_pixels"] > 0
    with Image.open(result["diff"]) as diff:
        assert diff.size == result["dimensions"]
        assert diff.getpixel((10, 10)) == (255, 0, 0)
    with Image.open(result["side_by_side"]) as pair:
        assert pair.width > diff.width
    assert result["report"].is_file()
    assert result["manifest"].is_file()
