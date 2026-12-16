"""Save page screenshots and create reviewable visual comparison artifacts."""

from __future__ import annotations

import json
import shutil
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageDraw
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

from ..browser_session import open_browser_session, save_browser_session
from .report import write_report

Viewport = tuple[int, int]
DEFAULT_VIEWPORT: Viewport = (1280, 800)


def capture_screenshot(
    url: str,
    output_path: str | Path,
    *,
    info_path: str | Path | None = None,
    profile: str | Path | None = None,
    headed: bool = False,
    viewport: Viewport = DEFAULT_VIEWPORT,
    full_page: bool = True,
    timeout: int = 30_000,
) -> dict[str, Any]:
    """Capture a URL using Browser Pilot's persistent session and save its state."""
    if not url.strip():
        raise ValueError("网址不能为空")
    width, height = _validate_viewport(viewport)
    if timeout < 1:
        raise ValueError("超时毫秒数须为正整数")
    output = Path(output_path).expanduser().resolve()
    info_output = (
        Path(info_path).expanduser().resolve()
        if info_path is not None
        else output.with_suffix(".json")
    )
    if info_output == output:
        raise ValueError("页面信息文件不能与截图使用同一路径")
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise RuntimeError(f"无法创建截图输出目录：{output.parent}（{exc}）") from exc
    try:
        info_output.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise RuntimeError(
            f"无法创建页面信息输出目录：{info_output.parent}（{exc}）"
        ) from exc

    temporary_output: Path | None = None
    try:
        try:
            with tempfile.NamedTemporaryFile(
                prefix=f".{output.stem}.",
                suffix=output.suffix or ".png",
                dir=output.parent,
                delete=False,
            ) as temporary_file:
                temporary_output = Path(temporary_file.name)
        except OSError as exc:
            raise RuntimeError(f"无法创建截图临时文件：{output}（{exc}）") from exc

        with sync_playwright() as playwright:
            context = open_browser_session(
                playwright, headed=headed, profile=profile, viewport=(width, height)
            )
            try:
                page = context.new_page()
                try:
                    response = page.goto(url, wait_until="load", timeout=timeout)
                except PlaywrightTimeoutError as exc:
                    raise RuntimeError(
                        f"页面加载超时（{timeout / 1000:g} 秒）：{url}"
                    ) from exc
                except PlaywrightError as exc:
                    raise RuntimeError(f"页面加载失败：{url}（{exc}）") from exc
                if response is not None and response.status >= 400:
                    raise RuntimeError(f"网页返回 HTTP {response.status}：{url}")

                final_url = page.url
                title = page.title().strip()
                try:
                    page.screenshot(
                        path=str(temporary_output),
                        full_page=full_page,
                        timeout=timeout,
                        animations="disabled",
                    )
                except PlaywrightTimeoutError as exc:
                    raise RuntimeError(
                        f"页面截图超时（{timeout / 1000:g} 秒），未能保存：{output}"
                    ) from exc
                except OSError as exc:
                    raise RuntimeError(f"截图无法写入：{output}（{exc}）") from exc
                except PlaywrightError as exc:
                    raise RuntimeError(f"页面截图失败，无法保存：{output}（{exc}）") from exc
            finally:
                try:
                    save_browser_session(context, profile=profile)
                finally:
                    context.close()

        try:
            temporary_output.replace(output)
        except OSError as exc:
            raise RuntimeError(f"截图无法写入：{output}（{exc}）") from exc
    finally:
        if temporary_output is not None:
            temporary_output.unlink(missing_ok=True)

    with Image.open(output) as image:
        dimensions = image.size
    info = {
        "screenshot": output,
        "url": final_url,
        "title": title,
        "viewport": [width, height],
        "dimensions": list(dimensions),
        "capture_mode": "full-page" if full_page else "first-screen",
    }
    try:
        info_output.write_text(
            json.dumps(
                {**info, "screenshot": str(output)}, ensure_ascii=False, indent=2
            )
            + "\n",
            encoding="utf-8",
        )
    except OSError as exc:
        raise RuntimeError(
            f"截图已保存：{output}；页面信息文件无法写入：{info_output}（{exc}）"
        ) from exc
    return {**info, "info": info_output}


def compare_screenshots(
    before_path: str | Path,
    after_path: str | Path,
    output_dir: str | Path,
) -> dict[str, Any]:
    """Copy a screenshot pair and write a side-by-side image, red diff, and report."""
    before_source = Path(before_path).expanduser().resolve()
    after_source = Path(after_path).expanduser().resolve()
    if not before_source.is_file():
        raise FileNotFoundError(f"找不到前一次截图：{before_source}")
    if not after_source.is_file():
        raise FileNotFoundError(f"找不到后一次截图：{after_source}")
    output = Path(output_dir).expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)
    before = output / "before.png"
    after = output / "after.png"
    _copy_unless_same(before_source, before)
    _copy_unless_same(after_source, after)

    with Image.open(before) as before_file, Image.open(after) as after_file:
        before_image = before_file.convert("RGB")
        after_image = after_file.convert("RGB")
    width = max(before_image.width, after_image.width)
    height = max(before_image.height, after_image.height)
    before_canvas = Image.new("RGB", (width, height), "white")
    after_canvas = Image.new("RGB", (width, height), "white")
    before_canvas.paste(before_image, (0, 0))
    after_canvas.paste(after_image, (0, 0))

    difference = ImageChops.difference(before_canvas, after_canvas)
    channels = difference.split()
    changed_mask = ImageChops.lighter(
        ImageChops.lighter(channels[0], channels[1]), channels[2]
    ).point(lambda value: 255 if value else 0)
    if before_image.size != after_image.size:
        draw = ImageDraw.Draw(changed_mask)
        row_boundaries = sorted({0, before_image.height, after_image.height, height})
        for row_start, row_end in zip(row_boundaries, row_boundaries[1:]):
            before_row_width = (
                before_image.width if row_start < before_image.height else 0
            )
            after_row_width = (
                after_image.width if row_start < after_image.height else 0
            )
            if before_row_width != after_row_width:
                draw.rectangle(
                    (
                        min(before_row_width, after_row_width),
                        row_start,
                        max(before_row_width, after_row_width) - 1,
                        row_end - 1,
                    ),
                    fill=255,
                )
    changed_pixels = sum(changed_mask.histogram()[1:])
    changed_bounds = changed_mask.getbbox()

    diff = before_canvas.convert("L").convert("RGB")
    red = Image.new("RGB", (width, height), (255, 0, 0))
    diff.paste(red, (0, 0), changed_mask)
    diff_path = output / "diff.png"
    diff.save(diff_path, format="PNG")

    gutter, header = 24, 46
    side_by_side = Image.new("RGB", (width * 2 + gutter, height + header), (245, 247, 250))
    labels = ImageDraw.Draw(side_by_side)
    labels.text((8, 14), "BEFORE", fill=(30, 40, 52))
    labels.text((width + gutter + 8, 14), "AFTER", fill=(30, 40, 52))
    side_by_side.paste(before_image, (0, header))
    side_by_side.paste(after_image, (width + gutter, header))
    side_path = output / "side-by-side.png"
    side_by_side.save(side_path, format="PNG")

    total_pixels = width * height
    metrics: dict[str, Any] = {
        "before": before,
        "after": after,
        "diff": diff_path,
        "side_by_side": side_path,
        "dimensions": (width, height),
        "before_dimensions": before_image.size,
        "after_dimensions": after_image.size,
        "changed_pixels": changed_pixels,
        "changed_bounds": changed_bounds,
        "total_pixels": total_pixels,
        "changed_percent": changed_pixels * 100 / total_pixels if total_pixels else 0,
        "dimension_changed": before_image.size != after_image.size,
    }
    report = write_report(metrics, output / "report.html")
    manifest_path = output / "manifest.json"
    manifest = {
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "before": before.name,
        "after": after.name,
        "diff": diff_path.name,
        "side_by_side": side_path.name,
        "report": report.name,
        "before_dimensions": list(before_image.size),
        "after_dimensions": list(after_image.size),
        "changed_pixels": changed_pixels,
        "changed_bounds": list(changed_bounds) if changed_bounds else None,
        "total_pixels": total_pixels,
        "changed_percent": metrics["changed_percent"],
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for image in (
        before_image,
        after_image,
        before_canvas,
        after_canvas,
        difference,
        *channels,
        changed_mask,
        diff,
        red,
        side_by_side,
    ):
        image.close()
    return {**metrics, "report": report, "manifest": manifest_path}


def compare_urls(
    before_url: str,
    after_url: str,
    output_dir: str | Path,
    *,
    profile: str | Path | None = None,
    headed: bool = False,
    viewport: Viewport = DEFAULT_VIEWPORT,
    full_page: bool = True,
    timeout: int = 30_000,
) -> dict[str, Any]:
    """Capture two URLs with matching settings and compare their screenshots."""
    if not before_url.strip() or not after_url.strip():
        raise ValueError("前后网址不能为空")
    width, height = _validate_viewport(viewport)
    if timeout < 1:
        raise ValueError("超时毫秒数须为正整数")

    output = Path(output_dir).expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="browser-pilot-visual-diff-") as temporary:
        temporary_dir = Path(temporary)
        before_capture = capture_screenshot(
            before_url,
            temporary_dir / "before.png",
            profile=profile,
            headed=headed,
            viewport=(width, height),
            full_page=full_page,
            timeout=timeout,
        )
        after_capture = capture_screenshot(
            after_url,
            temporary_dir / "after.png",
            profile=profile,
            headed=headed,
            viewport=(width, height),
            full_page=full_page,
            timeout=timeout,
        )
        comparison = compare_screenshots(
            before_capture["screenshot"], after_capture["screenshot"], output
        )
    before_capture["screenshot"] = comparison["before"]
    after_capture["screenshot"] = comparison["after"]
    return {
        **comparison,
        "before_capture": before_capture,
        "after_capture": after_capture,
    }

def _copy_unless_same(source: Path, destination: Path) -> None:
    if source != destination:
        shutil.copyfile(source, destination)


def _validate_viewport(viewport: Viewport) -> Viewport:
    try:
        width, height = int(viewport[0]), int(viewport[1])
    except (IndexError, TypeError, ValueError) as exc:
        raise ValueError("视口须包含正整数宽度和高度") from exc
    if width < 1 or height < 1:
        raise ValueError("视口须包含正整数宽度和高度")
    return width, height
