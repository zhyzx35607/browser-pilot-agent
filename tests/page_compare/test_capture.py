from pathlib import Path

from PIL import Image

from browser_pilot.page_compare.capture import capture_page, compare_images


def test_capture_dimensions_and_selected_region(tmp_path: Path) -> None:
    page = tmp_path / "fixture.html"
    page.write_text(
        "<style>body{height:400px;margin:0}.target{position:absolute;left:20px;top:200px;"
        "width:40px;height:30px;background:#2680eb}</style><div class=target></div>",
        encoding="utf-8",
    )
    viewport_image = capture_page(page.as_uri(), tmp_path / "page.png", (120, 80))
    selected_image = capture_page(
        page.as_uri(), tmp_path / "selected.png", (120, 80), selector=".target"
    )

    assert (viewport_image["width"], viewport_image["height"]) == (120, 80)
    selected_region = selected_image["region"]
    assert selected_region is not None
    x, y, width, height = selected_region
    assert x == 20 and 0 <= y <= 50
    assert (width, height) == (40, 30)
    assert (selected_image["width"], selected_image["height"]) == (40, 30)


def test_identical_images_have_no_highlighted_pixels(tmp_path: Path) -> None:
    before = tmp_path / "before.png"
    after = tmp_path / "after.png"
    diff = tmp_path / "diff.png"
    Image.new("RGB", (12, 8), "white").save(before)
    Image.new("RGB", (12, 8), "white").save(after)

    result = compare_images(before, after, diff)

    assert result == {
        "changed_pixels": 0,
        "total_pixels": 96,
        "width": 12,
        "height": 8,
        "dimensions": (12, 8),
    }
    assert Image.open(diff).size == (12, 8)


def test_changed_pixel_is_highlighted_in_diff(tmp_path: Path) -> None:
    before = tmp_path / "before.png"
    after = tmp_path / "after.png"
    diff = tmp_path / "diff.png"
    Image.new("RGB", (4, 3), "white").save(before)
    changed = Image.new("RGB", (4, 3), "white")
    changed.putpixel((2, 1), (0, 0, 0))
    changed.save(after)

    result = compare_images(before, after, diff)

    assert result["changed_pixels"] == 1
    with Image.open(diff) as highlighted:
        assert highlighted.getpixel((2, 1)) == (255, 0, 0)
