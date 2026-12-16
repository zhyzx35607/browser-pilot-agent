import json
from pathlib import Path

from PIL import Image

from browser_pilot.screenshot_compare import (
    capture_screenshot,
    compare_screenshots,
    compare_urls,
)


def test_local_page_screenshots_create_openable_comparison_artifacts(tmp_path: Path) -> None:
    before_page = tmp_path / "before.html"
    after_page = tmp_path / "after.html"
    before_page.write_text(
        "<title>改版前</title>"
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

    capture = capture_screenshot(
        before_page.as_uri(), before, profile=profile, viewport=(160, 120)
    )
    capture_screenshot(after_page.as_uri(), after, profile=profile, viewport=(160, 120))
    result = compare_screenshots(before, after, tmp_path / "comparison")

    assert capture["title"] == "改版前"
    assert capture["url"] == before_page.as_uri()
    assert capture["info"] == before.with_suffix(".json")
    page_info = json.loads(capture["info"].read_text(encoding="utf-8"))
    assert page_info["title"] == "改版前"
    assert page_info["url"] == before_page.as_uri()
    assert page_info["screenshot"] == str(before.resolve())
    assert result["changed_pixels"] > 0
    with Image.open(result["diff"]) as diff:
        assert diff.size == result["dimensions"]
        assert diff.getpixel((10, 10)) == (255, 0, 0)
    with Image.open(result["side_by_side"]) as pair:
        assert pair.width > diff.width
    assert result["report"].is_file()
    assert result["manifest"].is_file()


def test_comparison_reports_tight_bounds_including_added_image_area(tmp_path: Path) -> None:
    before = tmp_path / "before.png"
    after = tmp_path / "after.png"
    Image.new("RGB", (3, 4), "white").save(before)
    changed = Image.new("RGB", (4, 4), "white")
    changed.putpixel((2, 1), (0, 0, 0))
    changed.save(after)

    result = compare_screenshots(before, after, tmp_path / "comparison")

    assert result["changed_bounds"] == (2, 0, 4, 4)
    manifest = json.loads(result["manifest"].read_text(encoding="utf-8"))
    assert manifest["changed_bounds"] == [2, 0, 4, 4]
    assert "高亮像素包围范围：x=2，y=0，宽=2，高=4。" in result["report"].read_text(encoding="utf-8")


def test_crossed_dimensions_do_not_mark_uncovered_corner(tmp_path: Path) -> None:
    for index, (before_size, after_size) in enumerate(
        (((3, 4), (4, 3)), ((4, 3), (3, 4)))
    ):
        before = tmp_path / f"before-{index}.png"
        after = tmp_path / f"after-{index}.png"
        Image.new("RGB", before_size, "white").save(before)
        Image.new("RGB", after_size, "white").save(after)

        result = compare_screenshots(
            before, after, tmp_path / f"comparison-{index}"
        )

        assert result["changed_pixels"] == 6
        assert result["changed_bounds"] == (0, 0, 4, 4)
        assert result["dimension_changed"] is True
        with Image.open(result["diff"]) as diff:
            assert diff.getpixel((3, 3)) != (255, 0, 0)


def test_compare_urls_captures_both_pages_and_publishes_artifacts(
    tmp_path: Path,
) -> None:
    before_page = tmp_path / "before.html"
    after_page = tmp_path / "after.html"
    before_page.write_text(
        "<title>Before</title><style>body{background:#165dd0}</style>",
        encoding="utf-8",
    )
    after_page.write_text(
        "<title>After</title><style>body{background:#c03535}</style>",
        encoding="utf-8",
    )
    output = tmp_path / "comparison"

    result = compare_urls(
        before_page.as_uri(),
        after_page.as_uri(),
        output,
        profile=tmp_path / "browser-profile",
        viewport=(160, 120),
    )

    assert result["before_capture"]["title"] == "Before"
    assert result["after_capture"]["title"] == "After"
    assert result["before_capture"]["screenshot"] == output / "before.png"
    assert result["after_capture"]["screenshot"] == output / "after.png"
    assert result["changed_pixels"] > 0
    for artifact in (
        "before.png",
        "after.png",
        "diff.png",
        "side-by-side.png",
        "report.html",
        "manifest.json",
    ):
        assert (output / artifact).is_file()
    assert {path.name for path in output.iterdir()} == {
        "before.png",
        "after.png",
        "diff.png",
        "side-by-side.png",
        "report.html",
        "manifest.json",
    }
    assert not list(output.glob(".screenshot-compare-*"))
