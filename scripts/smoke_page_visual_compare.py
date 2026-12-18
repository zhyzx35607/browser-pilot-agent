#!/usr/bin/env python3
"""用真实 Chromium 验证网页基线、按钮位移、尺寸变化和离线报告。"""

from __future__ import annotations

import argparse
import hashlib
import http.server
import json
import math
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Sequence

ROOT = Path(__file__).resolve().parents[1]


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass


def cli_prefix() -> list[str]:
    executable = shutil.which("browser-pilot")
    if executable:
        return [executable]
    return [sys.executable, "-m", "browser_pilot.cli"]


def run_cli(
    prefix: Sequence[str], *arguments: str, temp_dir: Path, output_log: Path
) -> None:
    environment = os.environ.copy()
    environment["TMPDIR"] = str(temp_dir)
    environment["BROWSER_PILOT_PROFILE"] = str(temp_dir / "profile")
    command = [*prefix, *arguments]
    failure: subprocess.TimeoutExpired | OSError | None = None
    try:
        result = subprocess.run(
            command,
            cwd=ROOT,
            env=environment,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
        )
        stdout, stderr = result.stdout, result.stderr
        exit_code: int | str = result.returncode
    except subprocess.TimeoutExpired as error:
        failure = error
        stdout, stderr = error.stdout or "", error.stderr or ""
        exit_code = "未正常退出（超过 120 秒，已终止）"
    except OSError as error:
        failure = error
        stdout, stderr = "", str(error)
        exit_code = "未启动"
    streams = [
        stream.decode("utf-8", errors="replace") if isinstance(stream, bytes) else stream
        for stream in (stdout, stderr)
    ]
    record = (
        f"$ {shlex.join(command)}\n标准输出：\n{streams[0]}\n"
        f"标准错误：\n{streams[1]}\n退出码：{exit_code}\n\n"
    )
    with output_log.open("a", encoding="utf-8") as log:
        log.write(record)
    print(record, end="", flush=True)
    if failure or exit_code != 0:
        raise RuntimeError(f"命令执行失败（{exit_code}），完整日志：{output_log}") from failure


def page_html(*, revised: bool) -> str:
    heading = "更新后的页面" if revised else "更新前的页面"
    description = "订单已确认，可以继续操作。" if revised else "订单待确认，请先查看详情。"
    button = "确认更新" if revised else "查看详情"
    color = "#b42318" if revised else "#175cd3"
    transform = "translate(48px, 16px)" if revised else "none"
    extra = '<p class="added">新增说明：此区域用于验证整页截图的高度变化。</p>' if revised else ""
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>网页视觉比较烟测</title>
  <style>
    * {{ box-sizing: border-box; }}
    body {{ margin: 0; background: #f2f4f7; color: #101828; font: 20px/1.5 Arial, sans-serif; }}
    main {{ width: min(760px, calc(100% - 40px)); margin: 48px auto; padding: 32px; background: white; }}
    h1 {{ margin-top: 0; font-size: 32px; }}
    .card {{ padding: 24px; color: white; background: {color}; }}
    .actions {{ padding-top: 24px; min-height: 100px; }}
    button {{ width: 160px; height: 48px; border: 0; border-radius: 8px; background: #175cd3; color: white; font: inherit; transform: {transform}; }}
    .added {{ margin-top: 720px; padding: 24px; background: #fef0c7; }}
  </style>
</head>
<body><main><h1>{heading}</h1><p data-smoke-text>{description}</p>
<div class="card">稳定的本地视觉测试页面</div>
<div class="actions"><button data-smoke-button>{button}</button></div>{extra}</main></body>
</html>
"""


def hash_tree(directory: Path) -> dict[str, str]:
    return {
        path.relative_to(directory).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(directory.rglob("*"))
        if path.is_file()
    }


def measure_fixture(url: str, viewports: dict) -> dict:
    from playwright.sync_api import sync_playwright

    measurements = {}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            for name, capture in viewports.items():
                width, height = capture["viewport"]
                page = browser.new_page(
                    viewport={"width": width, "height": height},
                    device_scale_factor=1,
                    is_mobile=name == "mobile",
                )
                page.goto(url, wait_until="load")
                measurements[name] = page.evaluate(
                    """() => {
                      const button = document.querySelector('[data-smoke-button]');
                      const rect = button.getBoundingClientRect();
                      return {
                        button: {x: rect.x, y: rect.y, right: rect.right, bottom: rect.bottom},
                        button_text: button.textContent,
                        text: document.querySelector('[data-smoke-text]').textContent,
                        height: document.documentElement.scrollHeight
                      };
                    }"""
                )
                page.close()
        finally:
            browser.close()
    return measurements


def count_red_pixels(image) -> int:
    pixels = (
        image.get_flattened_data()
        if hasattr(image, "get_flattened_data")
        else image.getdata()
    )
    return sum(
        1 for red, green, blue in pixels if red > 180 and green < 90 and blue < 90
    )


def inspect_report(
    output: Path, *, before: dict, after: dict | None = None
) -> dict:
    expect_changes = after is not None
    report_path = output / "report.html"
    manifest_path = output / "manifest.json"
    if not report_path.is_file() or not manifest_path.is_file():
        raise RuntimeError(f"缺少报告或比较清单：{output}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    comparisons = manifest.get("comparisons", [])
    if len(comparisons) != 2 or {item.get("name") for item in comparisons} != {
        "desktop", "mobile"
    }:
        raise RuntimeError(f"报告应包含桌面和手机两组比较：{output}")

    from PIL import Image

    images = set()
    metrics = {}
    for item in comparisons:
        name = item["name"]
        changed_pixels = int(item["changed_pixels"])
        changed_percent = float(item["changed_percent"])
        if expect_changes and (changed_pixels == 0 or changed_percent <= 0):
            raise RuntimeError(f"改版页面没有检出视觉变化：{name}，{item}")
        if not expect_changes and changed_percent > 0.01:
            raise RuntimeError(f"同版页面出现了意外的视觉变化：{item}")
        for key in ("before", "after", "diff"):
            image_path = (output / item[key]).resolve()
            if not image_path.is_relative_to(output) or not image_path.is_file():
                raise RuntimeError(f"截图缺失或不在报告目录内：{name} {key}，{image_path}")
            with Image.open(image_path) as image:
                if image.format != "PNG":
                    raise RuntimeError(f"截图不是 PNG：{image_path}")
                image.verify()
            images.add(image_path)
        diff_path = output / item["diff"]
        with Image.open(diff_path) as image_file:
            image = image_file.convert("RGB")
            red_pixels = count_red_pixels(image)
            button_red_pixels = []
            if after is not None:
                original, revised = before[name], after[name]
                if revised["button"]["x"] - original["button"]["x"] < 40:
                    raise RuntimeError(f"改版按钮没有明显向右移动：{name}")
                if (
                    original["text"] == revised["text"]
                    or original["button_text"] == revised["button_text"]
                ):
                    raise RuntimeError(f"改版页面或按钮文案没有变化：{name}")
                if (
                    revised["height"] <= original["height"]
                    or item["after_dimensions"][1] <= item["before_dimensions"][1]
                ):
                    raise RuntimeError(f"改版整页截图没有增高：{name}")
                for measurement in (original, revised):
                    button = measurement["button"]
                    box = (
                        max(0, math.floor(button["x"])),
                        max(0, math.floor(button["y"])),
                        min(image.width, math.ceil(button["right"])),
                        min(image.height, math.ceil(button["bottom"])),
                    )
                    with image.crop(box) as region:
                        button_red_pixels.append(count_red_pixels(region))
                if not all(button_red_pixels):
                    raise RuntimeError(f"按钮原位置或新位置没有红色差异像素：{name}")
            image.close()
        if expect_changes and red_pixels == 0:
            raise RuntimeError(f"改版差异图没有红色高亮：{diff_path}")
        if not expect_changes and red_pixels:
            raise RuntimeError(f"同版差异图出现了红色高亮：{diff_path}")
        metrics[name] = {
            "changed_pixels": changed_pixels,
            "changed_percent": changed_percent,
            "red_pixels": red_pixels,
            "button_red_pixels": button_red_pixels,
            "before_dimensions": item["before_dimensions"],
            "after_dimensions": item["after_dimensions"],
        }

    from playwright.sync_api import sync_playwright

    errors = {"console.error": [], "pageerror": [], "HTTP5xx": [], "external_requests": []}
    preview = output / "report-preview.png"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            context = browser.new_context(
                offline=True, viewport={"width": 1440, "height": 1000}
            )
            page = context.new_page()
            page.on(
                "console",
                lambda message: errors["console.error"].append(message.text)
                if message.type == "error" else None,
            )
            page.on("pageerror", lambda error: errors["pageerror"].append(str(error)))
            context.on(
                "response",
                lambda response: errors["HTTP5xx"].append(response.url)
                if response.status >= 500 else None,
            )
            context.on(
                "request",
                lambda request: errors["external_requests"].append(request.url)
                if request.url.startswith(("http://", "https://")) else None,
            )
            page.goto(report_path.as_uri(), wait_until="load")
            page.wait_for_function(
                "[...document.images].every(image => image.complete && image.naturalWidth > 0)"
            )
            loaded = set(page.locator("img").evaluate_all(
                "images => images.map(image => image.currentSrc)"
            ))
            if loaded != {image.as_uri() for image in images}:
                raise RuntimeError(f"报告没有完整加载两组本地前后截图及差异图：{loaded}")
            page.screenshot(path=str(preview), full_page=True, animations="disabled")
            if any(errors.values()):
                raise RuntimeError(f"离线报告出现浏览器错误或网络请求：{errors}")
        finally:
            browser.close()
    expected_files = {"report.html", "manifest.json", preview.name} | {
        image.relative_to(output).as_posix() for image in images
    }
    if set(hash_tree(output)) != expected_files:
        raise RuntimeError(f"报告目录含有意外文件，可能导出了会话状态：{output}")
    print(f"离线报告验证通过：{report_path}；本地 PNG {len(images)} 张，浏览器错误和外部请求均为零")
    return {
        "comparisons": metrics,
        "loaded_png_files": len(images),
        "browser_errors": errors,
        "preview": str(preview),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        type=Path,
        help="将夹具、完整命令日志、截图预览和报告保留在此空目录中",
    )
    args = parser.parse_args()
    temp_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).expanduser().resolve()
    temp_parent.mkdir(parents=True, exist_ok=True)
    if args.out:
        work_dir = args.out.expanduser().resolve()
        if work_dir.exists() and any(work_dir.iterdir()):
            parser.error(f"--out 必须是空目录：{work_dir}")
        work_dir.mkdir(parents=True, exist_ok=True)
    else:
        work_dir = Path(tempfile.mkdtemp(prefix="page-visual-compare-", dir=temp_parent))

    fixture_dir = work_dir / "fixture"
    fixture_dir.mkdir()
    fixture = fixture_dir / "index.html"
    fixture.write_text(page_html(revised=False), encoding="utf-8")
    baseline = work_dir / "baseline"
    unchanged = work_dir / "unchanged"
    changed = work_dir / "changed"
    output_log = work_dir / "commands.log"
    runtime = Path(tempfile.mkdtemp(prefix="page-visual-runtime-", dir=temp_parent))
    os.environ["TMPDIR"] = str(runtime)

    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0),
        lambda *args, **kwargs: QuietHandler(*args, directory=str(fixture_dir), **kwargs),
    )
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/index.html"
        prefix = cli_prefix()
        run_cli(
            prefix, "visual-baseline", url, "--out", str(baseline),
            temp_dir=runtime, output_log=output_log,
        )
        baseline_snapshot = hash_tree(baseline)
        if set(baseline_snapshot) != {"baseline.json", "images/desktop.png", "images/mobile.png"}:
            raise RuntimeError(f"基线文件缺失或含有额外的会话状态文件：{baseline_snapshot}")
        baseline_manifest = json.loads((baseline / "baseline.json").read_text(encoding="utf-8"))
        before = measure_fixture(url, baseline_manifest["viewports"])

        run_cli(
            prefix,
            "visual-compare",
            str(baseline),
            "--url",
            url,
            "--out",
            str(unchanged),
            temp_dir=runtime,
            output_log=output_log,
        )
        unchanged_checks = inspect_report(unchanged, before=before)

        fixture.write_text(page_html(revised=True), encoding="utf-8")
        run_cli(
            prefix,
            "visual-compare",
            str(baseline),
            "--url",
            url,
            "--out",
            str(changed),
            temp_dir=runtime,
            output_log=output_log,
        )
        after = measure_fixture(url, baseline_manifest["viewports"])
        changed_checks = inspect_report(changed, before=before, after=after)

        baseline_after = hash_tree(baseline)
        if baseline_after != baseline_snapshot:
            raise RuntimeError("视觉比较修改了已保存的基线文件")
        state_exports = [
            path for path in runtime.rglob("*.json")
            if any(name in path.name.lower().replace("_", "-") for name in (
                "storage-state", "session-state"
            ))
        ]
        if state_exports:
            raise RuntimeError(f"视觉命令意外导出了会话状态文件：{state_exports}")
        (work_dir / "checks.json").write_text(
            json.dumps({
                "baseline_before": baseline_snapshot,
                "baseline_after": baseline_after,
                "fixture_before": before,
                "fixture_after": after,
                "unchanged": unchanged_checks,
                "changed": changed_checks,
                "session_state_exports": [],
            }, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"真实 Chromium 网页视觉烟测通过：{work_dir}")
        print("基线树 SHA-256 未变，未导出会话状态文件。")
        print(f"完整命令日志与退出码：{output_log}")
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)
        shutil.rmtree(runtime)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
