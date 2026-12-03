"""Playwright page capture and pixel-level screenshot comparison."""

from __future__ import annotations

import math
from pathlib import Path
from typing import TypeAlias

from PIL import Image
from playwright.sync_api import sync_playwright


VIEWPORTS = {"desktop": (1440, 900), "mobile": (390, 844)}
Viewport: TypeAlias = tuple[int, int]
Region: TypeAlias = tuple[int, int, int, int]


def capture_page(
    url: str,
    output_path: str | Path,
    viewport: Viewport,
    selector: str | None = None,
    region: Region | None = None,
    disable_animations: bool = True,
) -> dict[str, object]:
    """Capture a page at a fixed viewport, optionally clipping to a region.

    ``selector`` clips to that element's visible bounding box. ``region`` is an
    (x, y, width, height) clip in viewport CSS pixels. The two are exclusive.
    """
    width, height = viewport
    if width < 1 or height < 1:
        raise ValueError("Viewport width and height must be positive")
    if selector and region is not None:
        raise ValueError("Choose either a selector or a pixel region, not both")

    clip: dict[str, float] | None = None
    coordinates: Region | None = None
    if region is not None:
        x, y, clip_width, clip_height = region
        coordinates = _viewport_clip(x, y, clip_width, clip_height, width, height)
    output = Path(output_path).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page(
                viewport={"width": width, "height": height}, device_scale_factor=1
            )
            page.goto(url, wait_until="load")
            if selector:
                locator = page.locator(selector).first
                locator.scroll_into_view_if_needed()
                box = locator.bounding_box()
                if box is None:
                    raise ValueError(f"No visible element matches selector {selector!r}")
                left = math.floor(box["x"])
                top = math.floor(box["y"])
                right = math.ceil(box["x"] + box["width"])
                bottom = math.ceil(box["y"] + box["height"])
                coordinates = _viewport_clip(
                    left, top, right - left, bottom - top, width, height
                )
            if coordinates is not None:
                x, y, clip_width, clip_height = coordinates
                clip = {
                    "x": x,
                    "y": y,
                    "width": clip_width,
                    "height": clip_height,
                }
            page.screenshot(
                path=str(output),
                clip=clip,
                animations="disabled" if disable_animations else "allow",
            )
        finally:
            browser.close()

    with Image.open(output) as image:
        image_width, image_height = image.size
    return {
        "path": str(output),
        "width": image_width,
        "height": image_height,
        "region": coordinates,
    }


def compare_images(
    before_path: str | Path,
    after_path: str | Path,
    diff_path: str | Path,
) -> dict[str, int | tuple[int, int]]:
    """Write a highlighted pixel-difference image and return its pixel counts.

    Exact RGB differences count as changed. The output keeps the baseline in
    grayscale and marks changed pixels in red for a clear offline report image.
    """
    output = Path(diff_path).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(before_path) as before_file, Image.open(after_path) as after_file:
        before = before_file.convert("RGB")
        after = after_file.convert("RGB")
        if before.size != after.size:
            raise ValueError(
                "Images must have matching dimensions; "
                f"got {before.width}x{before.height} and {after.width}x{after.height}"
            )
        baseline_gray = before.convert("L").convert("RGB")
        before_pixels = before.load()
        after_pixels = after.load()
        diff = baseline_gray.load()
        changed = 0
        for y in range(before.height):
            for x in range(before.width):
                if before_pixels[x, y] != after_pixels[x, y]:
                    diff[x, y] = (255, 0, 0)
                    changed += 1
        diff_image = baseline_gray
        diff_image.save(output, format="PNG")
        width, height = before.size
        before.close()
        after.close()
    return {
        "changed_pixels": changed,
        "total_pixels": width * height,
        "width": width,
        "height": height,
        "dimensions": (width, height),
    }


def _viewport_clip(
    x: int, y: int, width: int, height: int, viewport_width: int, viewport_height: int
) -> Region:
    if width < 1 or height < 1:
        raise ValueError("Region width and height must be positive")
    left = max(0, x)
    top = max(0, y)
    right = min(viewport_width, x + width)
    bottom = min(viewport_height, y + height)
    if right <= left or bottom <= top:
        raise ValueError("Region does not intersect the viewport")
    return (left, top, right - left, bottom - top)
