from pathlib import Path

import pytest
from PIL import Image

from browser_pilot.visual_compare.command import compare_images
from browser_pilot.visual_compare.report import write_visual_report


def test_diff_counts_exact_pixels_and_marks_changes_red(tmp_path: Path) -> None:
    before = tmp_path / "before.png"
    after = tmp_path / "after.png"
    diff = tmp_path / "diff.png"
    Image.new("RGB", (5, 4), "white").save(before)
    changed = Image.new("RGB", (5, 4), "white")
    changed.putpixel((2, 1), (0, 0, 0))
    changed.putpixel((4, 3), (0, 0, 255))
    changed.save(after)

    result = compare_images(before, after, diff)

    assert result["changed_pixels"] == 2
    assert result["total_pixels"] == 20
    with Image.open(diff) as highlighted:
        assert highlighted.getpixel((2, 1)) == (255, 0, 0)
        assert highlighted.getpixel((4, 3)) == (255, 0, 0)
        assert highlighted.getpixel((0, 0)) != (255, 0, 0)


def test_small_color_difference_is_highlighted_solid_red(tmp_path: Path) -> None:
    before = tmp_path / "before.png"
    after = tmp_path / "after.png"
    diff = tmp_path / "diff.png"
    Image.new("RGB", (1, 1), (255, 255, 255)).save(before)
    Image.new("RGB", (1, 1), (254, 254, 254)).save(after)

    result = compare_images(before, after, diff)

    assert result["changed_pixels"] == 1
    with Image.open(diff) as highlighted:
        assert highlighted.getpixel((0, 0)) == (255, 0, 0)


@pytest.mark.parametrize("before_size,after_size", [((4, 2), (2, 4)), ((2, 4), (4, 2))])
def test_crossed_dimensions_do_not_highlight_empty_canvas_corner(
    tmp_path: Path, before_size: tuple[int, int], after_size: tuple[int, int]
) -> None:
    before = tmp_path / "before.png"
    after = tmp_path / "after.png"
    diff = tmp_path / "diff.png"
    Image.new("RGB", before_size, "white").save(before)
    Image.new("RGB", after_size, "white").save(after)

    result = compare_images(before, after, diff)

    assert result["changed_pixels"] == 8
    assert result["dimensions"] == (4, 4)
    with Image.open(diff) as highlighted:
        assert highlighted.getpixel((3, 3)) == (255, 255, 255)
        assert highlighted.getpixel((3, 0)) == (255, 0, 0)
        assert highlighted.getpixel((0, 3)) == (255, 0, 0)


def test_different_image_heights_keep_natural_size_and_highlight_added_area(
    tmp_path: Path,
) -> None:
    before = tmp_path / "images" / "desktop" / "before.png"
    after = tmp_path / "images" / "desktop" / "after.png"
    diff = tmp_path / "images" / "desktop" / "diff.png"
    before.parent.mkdir(parents=True)
    Image.new("RGB", (2, 2), "white").save(before)
    taller = Image.new("RGB", (2, 4), "white")
    taller.putpixel((0, 0), (0, 0, 0))
    taller.save(after)

    result = compare_images(before, after, diff)

    assert result["dimension_changed"] is True
    assert result["dimensions"] == (2, 4)
    assert result["changed_pixels"] == 5  # one changed pixel plus the four added pixels
    with Image.open(diff) as highlighted:
        assert highlighted.size == (2, 4)
        assert highlighted.getpixel((0, 0)) == (255, 0, 0)
        assert highlighted.getpixel((0, 3)) == (255, 0, 0)

    report = write_visual_report(
        [
            {
                "label": "桌面",
                "before": before,
                "after": after,
                "diff": diff,
                "before_dimensions": (2, 2),
                "after_dimensions": (2, 4),
                "dimensions": result["dimensions"],
                "changed_pixels": result["changed_pixels"],
                "total_pixels": result["total_pixels"],
            }
        ],
        tmp_path / "report.html",
    )
    html = report.read_text(encoding="utf-8")
    assert "图片尺寸变化" in html and "原图按比例显示，没有拉伸" in html
    assert ".image-link img" in html and "height: auto" in html
    assert ".overlay-after-layer" in html
    assert "afterLayer.style.clipPath" in html
    assert 'href="images/desktop/before.png" target="_blank"' in html


def test_report_sanitizes_url_when_called_directly(tmp_path: Path) -> None:
    report = write_visual_report(
        [],
        tmp_path / "report.html",
        url="https://user:password@example.test/private?token=secret#section",
    )

    html = report.read_text(encoding="utf-8")
    assert "https://example.test/private" in html
    assert "user" not in html
    assert "password" not in html
    assert "token" not in html
    assert "secret" not in html
    assert "私人信息" in html
