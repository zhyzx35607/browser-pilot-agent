from pathlib import Path

from browser_pilot.page_compare.report import write_report


def test_report_links_images_and_explains_pixel_differences(tmp_path: Path) -> None:
    image_dir = tmp_path / "desktop"
    image_dir.mkdir()
    for name in ("before.png", "after.png", "diff.png"):
        (image_dir / name).write_bytes(b"png fixture")

    report = write_report(
        [{
            "label": "desktop",
            "before": image_dir / "before.png",
            "after": image_dir / "after.png",
            "diff": image_dir / "diff.png",
            "changed_pixels": 24,
            "total_pixels": 100,
            "dimensions": (10, 10),
            "selection": (3, 4, 5, 6),
        }],
        tmp_path / "report.html",
    )

    html = report.read_text(encoding="utf-8")
    assert 'src="desktop/before.png"' in html
    assert 'src="desktop/after.png"' in html
    assert 'src="desktop/diff.png"' in html
    assert 'type="range"' in html and "Overlay opacity" in html
    assert "<strong>24</strong> changed pixels out of 100 (24.00%)" in html
    assert "x=3, y=4, width=5, height=6" in html
    assert "does not infer their meaning" in html
