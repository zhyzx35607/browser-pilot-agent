#!/usr/bin/env python3
"""用真实 Chromium 验证网页截图、标注编辑和 PNG 下载。"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageChops
from playwright.sync_api import sync_playwright

from browser_pilot.annotated_capture.command import build_editor_html

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_PAGE = ROOT / "examples" / "page_export" / "article.html"


def run_smoke() -> None:
    if not EXAMPLE_PAGE.is_file():
        raise FileNotFoundError(f"缺少本地示例网页：{EXAMPLE_PAGE}")

    factory_dir = ROOT / ".factory"
    factory_dir.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="annotated-capture-smoke-", dir=factory_dir
    ) as temp_dir:
        work = Path(temp_dir)
        original_path = work / "网页原图.png"
        annotated_path = work / "网页标注.png"
        task_output_path = work / "任务入口标注.png"
        reedited_path = work / "重新编辑结果.png"
        profile_path = work / "browser-profile"

        cli = shutil.which("browser-pilot")
        if cli is None:
            raise FileNotFoundError("未找到 browser-pilot 命令，请通过 uv run 启动烟测")
        result = subprocess.run(
            [
                cli,
                "annotated-capture",
                EXAMPLE_PAGE.resolve().as_uri(),
                "--out",
                str(task_output_path),
                "--original",
                str(original_path),
                "--profile",
                str(profile_path),
                "--timeout",
                "20000",
                "--headless",
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        if str(original_path) not in result.stdout or str(task_output_path) not in result.stdout:
            raise AssertionError("任务入口没有报告实际保存的原图和标注图路径")

        with Image.open(original_path) as image:
            image.load()
            original_size = image.size
            original_png = original_path.read_bytes()
        if original_size[0] < 500 or original_size[1] < 1000:
            raise AssertionError(f"没有得到预期的整页截图：{original_size}")

        reedit_result = subprocess.run(
            [
                cli,
                "annotated-capture",
                "--edit",
                str(original_path),
                "--out",
                str(reedited_path),
                "--profile",
                str(profile_path),
                "--timeout",
                "20000",
                "--headless",
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        if str(original_path) not in reedit_result.stdout or str(reedited_path) not in reedit_result.stdout:
            raise AssertionError("重新编辑入口没有报告原图和新标注图路径")

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            context = browser.new_context(
                accept_downloads=True, viewport={"width": 1440, "height": 1000}
            )
            page = context.new_page()
            page.set_content(
                build_editor_html(original_png, annotated_path.name),
                wait_until="load",
            )
            page.wait_for_function("document.querySelector('#canvas').width > 0")
            canvas = page.locator("#canvas")
            bounds = canvas.bounding_box()
            if bounds is None:
                raise AssertionError("无法定位截图标注画布")

            left, top = bounds["x"], bounds["y"]
            width, height = bounds["width"], bounds["height"]

            page.get_by_test_id("tool-rect").click()
            page.mouse.move(left + width * 0.10, top + height * 0.12)
            page.mouse.down()
            page.mouse.move(left + width * 0.55, top + height * 0.32)
            page.mouse.up()

            page.get_by_test_id("tool-arrow").click()
            page.mouse.move(left + width * 0.68, top + height * 0.40)
            page.mouse.down()
            page.mouse.move(left + width * 0.84, top + height * 0.54)
            page.mouse.up()

            page.get_by_test_id("tool-text").click()
            page.get_by_test_id("text-input").fill("请检查此处")
            page.mouse.click(left + width * 0.18, top + height * 0.70)

            with page.expect_download(timeout=10_000) as download_info:
                page.get_by_test_id("save-annotation").click()
            download_info.value.save_as(str(annotated_path))
            context.close()
            browser.close()

        if not all(
            path.is_file()
            for path in (original_path, annotated_path, task_output_path, reedited_path)
        ):
            raise AssertionError("任务入口或编辑器没有保存原始截图及标注图")
        if original_path.read_bytes() != original_png:
            raise AssertionError("重新编辑时改动了保留的原始截图")
        with Image.open(original_path) as original:
            original.load()
            if original.format != "PNG" or original.size != original_size:
                raise AssertionError("原始截图不是预期尺寸的 PNG")
            for label, image_path in (
                ("任务入口标注图", task_output_path),
                ("框选、箭头与文字编辑结果", annotated_path),
                ("从原图重新编辑的结果", reedited_path),
            ):
                with Image.open(image_path) as annotated:
                    annotated.load()
                    if annotated.format != "PNG":
                        raise AssertionError(f"{label}不是 PNG")
                    if annotated.size != original_size:
                        raise AssertionError(
                            f"{label}尺寸与原图不同：{original_size} / {annotated.size}"
                        )
                    difference = ImageChops.difference(
                        original.convert("RGB"), annotated.convert("RGB")
                    )
                    if difference.getbbox() is None:
                        raise AssertionError(f"{label}与原始截图像素完全相同")

    print("网页截图、框选、箭头、文字和 PNG 保存冒烟验证通过。")


if __name__ == "__main__":
    run_smoke()
