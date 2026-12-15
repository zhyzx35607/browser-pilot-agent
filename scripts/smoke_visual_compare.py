"""用真实 Chromium 验证视觉基线、改版差异和离线报告。"""

from __future__ import annotations

import argparse
import functools
import http.server
import json
import shutil
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "visual_compare"


class SilentHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass


def run_cli(*arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "browser_pilot.cli", *arguments],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )


def require_success(result: subprocess.CompletedProcess[str], label: str) -> None:
    if result.returncode:
        raise RuntimeError(
            f"{label}失败（退出码 {result.returncode}）\n"
            f"标准输出：\n{result.stdout}\n标准错误：\n{result.stderr}"
        )
    if result.stdout:
        print(result.stdout, end="")


def compare_diff_regions(
    before_url: str,
    after_url: str,
    diff_path: Path,
    viewport: tuple[int, int],
) -> tuple[int, int]:
    """确保三个具名改动都在真实的差异图中留下了高亮像素。"""
    from PIL import Image
    from playwright.sync_api import sync_playwright

    expected = ("button-position", "button-color", "content-height")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        boxes_by_version: list[dict[str, dict[str, float]]] = []
        heights: list[int] = []
        for url in (before_url, after_url):
            page = browser.new_page(
                viewport={"width": viewport[0], "height": viewport[1]},
                device_scale_factor=1,
            )
            page.goto(url, wait_until="load")
            boxes = page.evaluate(
                """() => Object.fromEntries(
                  [...document.querySelectorAll('[data-smoke-change]')].map(node => {
                    const rect = node.getBoundingClientRect();
                    return [node.dataset.smokeChange, {
                      x: rect.x + scrollX, y: rect.y + scrollY,
                      right: rect.right + scrollX, bottom: rect.bottom + scrollY
                    }];
                  })
                )"""
            )
            boxes_by_version.append(boxes)
            heights.append(page.evaluate("document.documentElement.scrollHeight"))
            page.close()
        browser.close()

    for boxes in boxes_by_version:
        missing = [name for name in expected if name not in boxes]
        if missing:
            raise RuntimeError(f"演示页缺少可核验的改动标记：{', '.join(missing)}")
    if heights[1] <= heights[0]:
        raise RuntimeError(f"改版页面应更高，实际高度为 {heights[0]} -> {heights[1]}")

    with Image.open(diff_path) as diff_file:
        diff = diff_file.convert("RGB")
        width, height = diff.size
        pixels = diff.load()
        changed_total = 0
        for y in range(height):
            for x in range(width):
                red, green, blue = pixels[x, y]
                if red > 180 and green < 90 and blue < 90:
                    changed_total += 1
        for name in expected:
            regions = [boxes[name] for boxes in boxes_by_version]
            left = max(0, int(min(box["x"] for box in regions)) - 4)
            top = max(0, int(min(box["y"] for box in regions)) - 4)
            right = min(width, int(max(box["right"] for box in regions)) + 4)
            bottom = min(height, int(max(box["bottom"] for box in regions)) + 4)
            found = any(
                pixels[x, y][0] > 180
                and pixels[x, y][1] < 90
                and pixels[x, y][2] < 90
                for y in range(top, bottom)
                for x in range(left, right)
            )
            if not found:
                raise RuntimeError(
                    f"差异图未在已知变化“{name}”区域发现高亮像素："
                    f"({left}, {top})-({right}, {bottom})"
                )
        diff.close()
    if changed_total == 0:
        raise RuntimeError(f"差异图没有高亮像素：{diff_path}")
    return changed_total, heights[1] - heights[0]


def verify_offline_report(report_path: Path) -> None:
    from playwright.sync_api import sync_playwright

    external_requests: list[str] = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(
            offline=True, viewport={"width": 1440, "height": 1000}
        )
        page = context.new_page()
        page.on(
            "request",
            lambda request: external_requests.append(request.url)
            if request.url.startswith(("http://", "https://"))
            else None,
        )
        page.goto(report_path.resolve().as_uri(), wait_until="load")
        sections = page.locator("section.comparison")
        if sections.count() != 2:
            raise RuntimeError(f"报告应有桌面和手机两组比较，实际为 {sections.count()} 组")
        screenshots = page.locator(
            ".image-grid img, .overlay-stage img, .diff-figure img"
        )
        if screenshots.count() != 10:
            raise RuntimeError("报告每组应包含前后截图、叠图和差异图")
        page.wait_for_function(
            "[...document.images].every(image => image.complete && image.naturalWidth > 0)"
        )
        ratios = screenshots.evaluate_all(
            "images => images.map(image => ({ natural: image.naturalWidth / image.naturalHeight, "
            "shown: image.getBoundingClientRect().width / image.getBoundingClientRect().height }))"
        )
        for ratio in ratios:
            if abs(ratio["natural"] - ratio["shown"]) > 0.02:
                raise RuntimeError(f"报告中的原始截图比例被拉伸：{ratio}")

        slider = sections.first.locator("input.visual-slider")
        if slider.count() != 1:
            raise RuntimeError("报告中没有可交互的叠图滑块")
        slider.evaluate(
            "node => { node.value = '23'; node.dispatchEvent(new Event('input', {bubbles:true})); }"
        )
        overlay = sections.first.locator("img.overlay-after")
        if overlay.count() != 1:
            raise RuntimeError("报告中没有叠加的改版截图")
        clip_before = overlay.evaluate("node => getComputedStyle(node).clipPath")
        slider.evaluate(
            "node => { node.value = '81'; node.dispatchEvent(new Event('input', {bubbles:true})); }"
        )
        clip_after = overlay.evaluate("node => getComputedStyle(node).clipPath")
        if clip_before == clip_after:
            raise RuntimeError("移动滑块后叠图遮罩没有更新")
        slider.evaluate(
            """node => {
              const section = node.closest('.comparison');
              section.querySelector('.overlay-stage').style.width = '400px';
              section.querySelector('.overlay-after').style.width = '200px';
              node.value = '25';
              node.dispatchEvent(new Event('input', {bubbles:true}));
            }"""
        )
        aligned_clip = overlay.evaluate("node => getComputedStyle(node).clipPath")
        if "100px" not in aligned_clip:
            raise RuntimeError(f"不同宽度叠图的裁切未与舞台对齐：{aligned_clip}")

        original = page.locator('a.image-link[href$=".png"]').first
        if original.count() != 1:
            raise RuntimeError("报告没有可直接打开的原始截图链接")
        with context.expect_page() as opened:
            original.click()
        image_page = opened.value
        image_page.wait_for_load_state("load")
        if not image_page.url.endswith(".png"):
            raise RuntimeError(f"原图链接没有打开 PNG：{image_page.url}")
        if image_page.evaluate("document.images[0]?.naturalWidth || 0") == 0:
            raise RuntimeError("离线打开的原始 PNG 无法显示")
        if external_requests:
            raise RuntimeError(f"离线报告发起了外部网络请求：{external_requests}")
        context.close()
        browser.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        type=Path,
        default=ROOT / "results" / "visual-compare-smoke",
        help="烟测产物目录",
    )
    args = parser.parse_args()
    output = args.out.expanduser()
    if not output.is_absolute():
        output = ROOT / output
    output = output.resolve()
    if output.exists():
        shutil.rmtree(output)
    output.mkdir(parents=True)
    profile = output / "browser-profile"
    if not (EXAMPLE / "index.html").is_file() or not (EXAMPLE / "v2.html").is_file():
        raise RuntimeError(f"演示页尚未准备好：{EXAMPLE}")

    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), functools.partial(SilentHandler, directory=str(EXAMPLE))
    )
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        base_url = f"http://127.0.0.1:{server.server_address[1]}"
        baseline_url = f"{base_url}/"
        changed_url = f"{base_url}/v2.html"
        baseline = output / "基线"
        changed = output / "改版比较"
        unchanged = output / "同版比较"
        desktop = (1280, 900)
        mobile = (390, 844)

        result = run_cli(
            "visual-baseline",
            baseline_url,
            "--out",
            str(baseline),
            "--profile",
            str(profile),
            "--desktop",
            f"{desktop[0]}x{desktop[1]}",
            "--mobile",
            f"{mobile[0]}x{mobile[1]}",
        )
        require_success(result, "保存视觉基线")

        result = run_cli(
            "visual-compare",
            str(baseline),
            "--out",
            str(changed),
            "--url",
            changed_url,
            "--profile",
            str(profile),
        )
        require_success(result, "比较改版页面")
        changed_report = changed / "report.html"
        if not changed_report.is_file():
            raise RuntimeError(f"未生成改版比较报告：{changed_report}")
        changed_manifest = json.loads((changed / "manifest.json").read_text(encoding="utf-8"))
        changed_percentages = [
            float(item["changed_percent"]) for item in changed_manifest["comparisons"]
        ]
        if len(changed_percentages) != 2 or not all(value > 0 for value in changed_percentages):
            raise RuntimeError("改版报告没有记录像素变化比例")

        for viewport in ("desktop", "mobile"):
            before = changed / "images" / viewport / "before.png"
            after = changed / "images" / viewport / "after.png"
            diff = changed / "images" / viewport / "diff.png"
            if not all(path.is_file() for path in (before, after, diff)):
                raise RuntimeError(f"{viewport} 比较缺少前后截图或差异图")
            from PIL import Image

            with Image.open(before) as before_image, Image.open(after) as after_image:
                if before_image.width != after_image.width:
                    raise RuntimeError(f"{viewport} 前后截图宽度异常改变")
                if before_image.height == after_image.height:
                    raise RuntimeError(f"{viewport} 改版截图没有体现内容增高")
                if before_image.width / before_image.height == after_image.width / after_image.height:
                    raise RuntimeError(f"{viewport} 前后截图尺寸提示没有反映高度变化")
            changed_pixels, height_delta = compare_diff_regions(
                baseline_url, changed_url, diff, desktop if viewport == "desktop" else mobile
            )
            print(
                f"{viewport}：差异图高亮 {changed_pixels:,} 个像素，"
                f"改版页面增高 {height_delta}px"
            )

        result = run_cli(
            "visual-compare", str(baseline), "--out", str(unchanged), "--url", baseline_url,
            "--profile", str(profile),
        )
        require_success(result, "比较同版页面")
        unchanged_report = unchanged / "report.html"
        if not unchanged_report.is_file():
            raise RuntimeError(f"未生成同版比较报告：{unchanged_report}")
        unchanged_manifest = json.loads(
            (unchanged / "manifest.json").read_text(encoding="utf-8")
        )
        unchanged_percentages = [
            float(item["changed_percent"]) for item in unchanged_manifest["comparisons"]
        ]
        if len(unchanged_percentages) != 2 or any(
            value > 0.01 for value in unchanged_percentages
        ):
            raise RuntimeError(f"同版页面比较应无明显变化：{unchanged_percentages}")

        verify_offline_report(changed_report)
        print(f"真实浏览器视觉比较烟测通过：{changed_report}")
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
