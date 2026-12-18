"""用持久化 Chromium 会话保存及比较网页视觉基线。"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

from ..browser_session import open_browser_session
from .report import sanitize_url, url_requires_explicit_override, write_visual_report

Viewport = tuple[int, int]
DEFAULT_VIEWPORTS: dict[str, Viewport] = {
    "desktop": (1440, 900),
    "mobile": (390, 844),
}


def save_visual_baseline(
    url: str,
    *,
    out: str | Path,
    desktop: Viewport = DEFAULT_VIEWPORTS["desktop"],
    mobile: Viewport = DEFAULT_VIEWPORTS["mobile"],
    full_page: bool = True,
    timeout: int = 30_000,
    profile: str | Path | None = None,
    headed: bool = False,
    update: bool = False,
) -> dict[str, Any]:
    """Capture mobile and desktop baselines; replacement requires ``update=True``."""
    baseline_dir = Path(out).expanduser().resolve()
    manifest_path = baseline_dir / "baseline.json"
    if manifest_path.exists() and not update:
        raise FileExistsError(
            f"视觉基线已存在：{manifest_path}；如需明确更新，请使用 --update"
        )
    if not url.strip():
        raise ValueError("网址不能为空")
    safe_url = sanitize_url(url)
    requires_explicit_url = url_requires_explicit_override(url)
    if timeout < 1:
        raise ValueError("超时毫秒数须为正整数")
    viewports = {"desktop": _validate_viewport(desktop), "mobile": _validate_viewport(mobile)}
    baseline_dir.mkdir(parents=True, exist_ok=True)
    images_dir = baseline_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)

    # Capture every image before replacing any existing baseline file.
    with tempfile.TemporaryDirectory(prefix=".visual-baseline-", dir=baseline_dir) as temp:
        staged_dir = Path(temp)
        captures: dict[str, dict[str, Any]] = {}
        with sync_playwright() as playwright:
            for name, viewport in viewports.items():
                context = open_browser_session(
                    playwright,
                    headed=headed,
                    profile=profile,
                    viewport=viewport,
                    is_mobile=name == "mobile",
                )
                try:
                    page = context.new_page()
                    response = page.goto(url, wait_until="load", timeout=timeout)
                    if response is not None and response.status >= 400:
                        raise RuntimeError(f"网页返回 HTTP {response.status}：{safe_url}")
                    screenshot = staged_dir / f"{name}.png"
                    page.screenshot(
                        path=str(screenshot),
                        full_page=full_page,
                        timeout=timeout,
                        animations="disabled",
                    )
                    with Image.open(screenshot) as image:
                        dimensions = [image.width, image.height]
                    captures[name] = {
                        "viewport": list(viewport),
                        "image": f"images/{name}.png",
                        "dimensions": dimensions,
                        "title": page.title().strip(),
                    }
                    page.close()
                except PlaywrightTimeoutError:
                    raise RuntimeError(
                        f"页面加载或截图超过 {timeout / 1000:g} 秒：{safe_url}"
                    ) from None
                except (PlaywrightError, OSError):
                    raise RuntimeError(f"浏览器无法打开或截取页面：{safe_url}") from None
                finally:
                    try:
                        context.close()
                    except PlaywrightError:
                        pass

        for name in viewports:
            os.replace(staged_dir / f"{name}.png", images_dir / f"{name}.png")
        manifest = {
            "url": safe_url,
            "requires_explicit_url": requires_explicit_url,
            "capture_mode": "full-page" if full_page else "first-screen",
            "timeout_ms": timeout,
            "captured_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "viewports": captures,
        }
        temporary_manifest = baseline_dir / ".baseline.json.tmp"
        temporary_manifest.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        os.replace(temporary_manifest, manifest_path)
    return {"baseline": baseline_dir, "manifest": manifest_path, "viewports": captures}


def run_visual_compare(
    baseline: str | Path,
    *,
    out: str | Path,
    url: str | None = None,
    profile: str | Path | None = None,
    headed: bool = False,
    timeout: int | None = None,
) -> dict[str, Any]:
    """Capture the baseline URL with its original settings and write an offline report."""
    baseline_dir = Path(baseline).expanduser().resolve()
    manifest_path = baseline_dir / "baseline.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"找不到视觉基线清单：{manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest_url = manifest["url"]
    requires_explicit_url = manifest.get(
        "requires_explicit_url", url_requires_explicit_override(manifest_url)
    )
    if not url and requires_explicit_url:
        raise ValueError("基线网址包含未保存的凭据、查询参数或片段；请使用 --url 重新提供完整网址")
    capture_url = url or manifest["url"]
    safe_url = sanitize_url(capture_url)
    timeout_ms = timeout if timeout is not None else int(manifest.get("timeout_ms", 30_000))
    full_page = manifest.get("capture_mode", "full-page") == "full-page"
    output = Path(out).expanduser().resolve()
    images_dir = output / "images"
    output.mkdir(parents=True, exist_ok=True)
    comparisons: list[dict[str, Any]] = []

    with sync_playwright() as playwright:
        for name in ("desktop", "mobile"):
            capture = manifest["viewports"][name]
            viewport = _validate_viewport(tuple(capture["viewport"]))
            baseline_image = baseline_dir / capture["image"]
            baseline_image = baseline_image.resolve()
            if not baseline_image.is_relative_to(baseline_dir):
                raise ValueError("基线图片路径须位于基线目录中")
            if not baseline_image.is_file():
                raise FileNotFoundError(f"找不到基线截图：{baseline_image}")
            viewport_dir = images_dir / name
            viewport_dir.mkdir(parents=True, exist_ok=True)
            before_path = viewport_dir / "before.png"
            shutil.copyfile(baseline_image, before_path)
            after_path = viewport_dir / "after.png"
            context = open_browser_session(
                playwright,
                headed=headed,
                profile=profile,
                viewport=viewport,
                is_mobile=name == "mobile",
            )
            try:
                page = context.new_page()
                response = page.goto(capture_url, wait_until="load", timeout=timeout_ms)
                if response is not None and response.status >= 400:
                    raise RuntimeError(f"网页返回 HTTP {response.status}：{safe_url}")
                page.screenshot(
                    path=str(after_path),
                    full_page=full_page,
                    timeout=timeout_ms,
                    animations="disabled",
                )
                page.close()
            except PlaywrightTimeoutError:
                raise RuntimeError(
                    f"页面加载或截图超过 {timeout_ms / 1000:g} 秒：{safe_url}"
                ) from None
            except (PlaywrightError, OSError):
                after_path.unlink(missing_ok=True)
                raise RuntimeError(f"浏览器无法打开或截取页面：{safe_url}") from None
            finally:
                try:
                    context.close()
                except PlaywrightError:
                    pass

            before_size = _image_size(before_path)
            after_size = _image_size(after_path)
            diff_path = viewport_dir / "diff.png"
            metrics = compare_images(before_path, after_path, diff_path)
            comparisons.append(
                {
                    "label": "桌面" if name == "desktop" else "手机",
                    "name": name,
                    "viewport": list(viewport),
                    "before": before_path,
                    "after": after_path,
                    "diff": diff_path,
                    "before_dimensions": before_size,
                    "after_dimensions": after_size,
                    **metrics,
                }
            )

    report = write_visual_report(comparisons, output / "report.html", url=safe_url)
    result_manifest = {
        "baseline": str(manifest_path),
        "url": safe_url,
        "capture_mode": manifest.get("capture_mode", "full-page"),
        "comparisons": [
            {
                "name": item["name"],
                "viewport": item["viewport"],
                "before": Path(item["before"]).relative_to(output).as_posix()
                if Path(item["before"]).is_relative_to(output)
                else os.path.relpath(item["before"], output),
                "after": Path(item["after"]).relative_to(output).as_posix(),
                "diff": Path(item["diff"]).relative_to(output).as_posix(),
                "before_dimensions": list(item["before_dimensions"]),
                "after_dimensions": list(item["after_dimensions"]),
                "changed_pixels": item["changed_pixels"],
                "total_pixels": item["total_pixels"],
                "changed_percent": item["changed_pixels"] * 100 / item["total_pixels"],
            }
            for item in comparisons
        ],
        "report": report.name,
    }
    (output / "manifest.json").write_text(
        json.dumps(result_manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return {"report": report, "manifest": output / "manifest.json", "comparisons": comparisons}


def compare_images(
    before_path: str | Path,
    after_path: str | Path,
    diff_path: str | Path,
) -> dict[str, Any]:
    """Write a red pixel diff on a common canvas without rescaling either image."""
    output = Path(diff_path).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(before_path) as before_file, Image.open(after_path) as after_file:
        before = before_file.convert("RGB")
        after = after_file.convert("RGB")
    width = max(before.width, after.width)
    height = max(before.height, after.height)
    before_canvas = Image.new("RGB", (width, height), (255, 255, 255))
    after_canvas = Image.new("RGB", (width, height), (255, 255, 255))
    before_canvas.paste(before, (0, 0))
    after_canvas.paste(after, (0, 0))
    difference = ImageChops.difference(before_canvas, after_canvas)
    channels = difference.split()
    changed_mask = ImageChops.lighter(
        ImageChops.lighter(channels[0], channels[1]), channels[2]
    ).point(lambda value: 255 if value else 0)
    if before.size != after.size:
        # Treat newly added or removed image area as changed even if its pixels
        # happen to match the white canvas used to align the two screenshots.
        from PIL import ImageDraw

        draw = ImageDraw.Draw(changed_mask)
        row_boundaries = sorted({0, before.height, after.height})
        for row_start, row_end in zip(row_boundaries, row_boundaries[1:]):
            before_row_width = before.width if row_start < before.height else 0
            after_row_width = after.width if row_start < after.height else 0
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
    histogram = changed_mask.histogram()
    changed = sum(histogram[1:])

    diff = before_canvas.convert("L").convert("RGB")
    red = Image.new("RGB", (width, height), (255, 0, 0))
    diff.paste(red, (0, 0), changed_mask)
    diff.save(output, format="PNG")
    before.close()
    after.close()
    before_canvas.close()
    after_canvas.close()
    difference.close()
    for channel in channels:
        channel.close()
    changed_mask.close()
    red.close()
    diff.close()
    return {
        "changed_pixels": changed,
        "total_pixels": width * height,
        "width": width,
        "height": height,
        "dimensions": (width, height),
        "dimension_changed": _image_size(before_path) != _image_size(after_path),
    }


def _validate_viewport(viewport: tuple[int, int]) -> Viewport:
    try:
        width, height = int(viewport[0]), int(viewport[1])
    except (IndexError, TypeError, ValueError) as exc:
        raise ValueError("视口须包含正整数宽度和高度") from exc
    if width < 1 or height < 1:
        raise ValueError("视口须包含正整数宽度和高度")
    return width, height


def _image_size(path: str | Path) -> tuple[int, int]:
    with Image.open(path) as image:
        return image.size
