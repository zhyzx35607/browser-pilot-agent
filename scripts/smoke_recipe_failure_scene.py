#!/usr/bin/env python3
"""Exercise the checked-in recipe failure fixture and its corrected replay."""

from __future__ import annotations

import os
import shutil
import shlex
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Iterable, Iterator
from urllib.request import urlopen

from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
FIXTURE_DIR = ROOT / "examples" / "recipe-failure"
OUTDATED_RECIPE = FIXTURE_DIR / "outdated.yaml"
CORRECTED_RECIPE = FIXTURE_DIR / "corrected.yaml"
INDEX_PAGE = FIXTURE_DIR / "index.html"


class QuietFixtureHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, directory=str(FIXTURE_DIR), **kwargs)

    def log_message(self, format: str, *args: object) -> None:
        del format, args


def resolve_cli_prefix() -> list[str]:
    executable = shutil.which("browser-pilot")
    if executable:
        return [executable]
    uv = shutil.which("uv")
    if uv:
        return [uv, "run", "--project", str(ROOT), "browser-pilot"]
    raise RuntimeError("browser-pilot is not on PATH and uv is unavailable")


def run_cli(
    cli_prefix: list[str], *arguments: str
) -> subprocess.CompletedProcess[str]:
    command = [*cli_prefix, *arguments]
    environment = os.environ.copy()
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    result = subprocess.run(
        command,
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=120,
    )
    print(f"Command: {shlex.join(command)}")
    print(f"Exit code: {result.returncode}")
    return result


@contextmanager
def serve_example_page() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), QuietFixtureHandler)
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    page_url = f"http://127.0.0.1:{server.server_port}/index.html"
    try:
        for _ in range(50):
            if not server_thread.is_alive():
                raise RuntimeError("local example server exited before becoming ready")
            try:
                with urlopen(page_url, timeout=1) as response:
                    if response.status == 200:
                        break
            except OSError:
                time.sleep(0.1)
        else:
            raise RuntimeError("local example server did not become ready")
        yield page_url
    finally:
        server.shutdown()
        server.server_close()
        server_thread.join(timeout=5)


def require(
    condition: bool,
    message: str,
    result: subprocess.CompletedProcess[str] | None = None,
) -> None:
    if condition:
        return
    if result is not None:
        message += f"\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    raise RuntimeError(message)


def require_colors(image: Image.Image, colors: Iterable[tuple[int, int, int]]) -> None:
    remaining = set(colors)
    counts = {color: 0 for color in remaining}
    pixels = image.convert("RGB").tobytes()
    for offset in range(0, len(pixels), 3):
        pixel = tuple(pixels[offset : offset + 3])
        if pixel in remaining:
            counts[pixel] += 1
            if counts[pixel] >= 20:
                remaining.remove(pixel)
                if not remaining:
                    return
    missing = ", ".join(
        f"#{red:02x}{green:02x}{blue:02x} ({counts[(red, green, blue)]} pixels)"
        for red, green, blue in sorted(remaining)
    )
    raise RuntimeError(f"failure screenshot is missing visible fixture colors: {missing}")


def verify_failure_screenshot(
    screenshot_path: Path,
    result: subprocess.CompletedProcess[str],
) -> None:
    require(screenshot_path.is_file(), "CLI did not write failure.png", result)
    try:
        with Image.open(screenshot_path) as screenshot:
            screenshot.load()
            width, height = screenshot.size
            require(
                screenshot.format == "PNG",
                "failure.png is not a decoded PNG image",
                result,
            )
            require(
                width == 1280 and height >= 300,
                f"failure screenshot has unexpected dimensions: {width}x{height}",
                result,
            )
            require_colors(
                screenshot,
                (
                    (0xF7, 0xF3, 0xEE),
                    (0xFF, 0xFD, 0xFA),
                    (0xA9, 0x44, 0x2D),
                ),
            )
    except OSError as exc:
        raise RuntimeError(f"could not decode failure.png: {exc}") from exc


def main() -> int:
    for fixture in (OUTDATED_RECIPE, CORRECTED_RECIPE, INDEX_PAGE):
        if not fixture.is_file():
            raise RuntimeError(f"recipe failure fixture is missing: {fixture}")

    cli_prefix = resolve_cli_prefix()
    with serve_example_page() as page_url:
        temp_root = Path(os.environ.get("TMPDIR", tempfile.gettempdir()))
        with tempfile.TemporaryDirectory(
            prefix="browser-pilot-recipe-failure-", dir=temp_root
        ) as temporary:
            workspace = Path(temporary)
            failed_output = workspace / "outdated"
            corrected_output = workspace / "corrected"

            outdated = run_cli(
                cli_prefix,
                "recipe",
                "replay",
                str(OUTDATED_RECIPE.resolve()),
                "--url",
                page_url,
                "--out",
                str(failed_output),
            )
            require(
                outdated.returncode == 2,
                f"outdated recipe returned {outdated.returncode}, expected 2",
                outdated,
            )

            original_error = (
                "第 2 步断言失败：'#open-recipe' 的文本应等于 "
                "'立即开始烹饪'，实际为 '查看步骤'"
            )
            require(
                f"原始错误：{original_error}" in outdated.stderr,
                "CLI did not report the original Chinese stale-text assertion error",
                outdated,
            )
            failure_report_path = failed_output / "failure.report.md"
            require(
                failure_report_path.is_file(),
                "CLI did not write failure.report.md",
                outdated,
            )
            verify_failure_screenshot(failed_output / "failure.png", outdated)

            failure_report = failure_report_path.read_text(encoding="utf-8")
            retry_command = shlex.join(
                [
                    "browser-pilot",
                    "recipe",
                    "replay",
                    str(OUTDATED_RECIPE.resolve()),
                    "--url",
                    page_url,
                    "--out",
                    str(failed_output),
                ]
            )
            expected_failure_details = (
                "# 配方执行失败：番茄罗勒汤-过期配方",
                "- 失败步骤：第 2 步（断言）",
                "- 失败目标：#open-recipe",
                f"- 当前网址：{page_url}",
                f"- 失败截图：{failed_output / 'failure.png'}",
                f"- 原始错误：{original_error}",
                retry_command,
                "![失败现场截图](failure.png)",
            )
            for detail in expected_failure_details:
                require(
                    detail in failure_report,
                    f"failure report is missing expected detail: {detail}",
                    outdated,
                )
            expected_terminal_details = (
                f"失败现场报告：{failure_report_path}",
                f"失败现场截图：{failed_output / 'failure.png'}",
                "可手动执行以下脱敏命令重试（不会自动执行）：",
                retry_command,
            )
            for detail in expected_terminal_details:
                require(
                    detail in outdated.stderr,
                    f"CLI stderr is missing expected detail: {detail}",
                    outdated,
                )

            validation = run_cli(
                cli_prefix, "recipe", "validate", str(CORRECTED_RECIPE.resolve())
            )
            require(
                validation.returncode == 0,
                "corrected recipe validation failed",
                validation,
            )
            require(
                "配方有效：番茄罗勒汤-修正版（5 步）" in validation.stdout,
                "validation output did not identify the corrected recipe",
                validation,
            )

            corrected = run_cli(
                cli_prefix,
                "recipe",
                "replay",
                str(CORRECTED_RECIPE.resolve()),
                "--url",
                page_url,
                "--out",
                str(corrected_output),
            )
            require(
                corrected.returncode == 0,
                "corrected recipe replay failed",
                corrected,
            )
            cli_final_assertion = "第 5 步（断言）：已通过断言"
            require(
                "任务配方已完成：番茄罗勒汤-修正版" in corrected.stdout
                and cli_final_assertion in corrected.stdout,
                "corrected replay CLI output did not confirm the final selector text",
                corrected,
            )
            success_report_path = corrected_output / "report.md"
            require(
                success_report_path.is_file(),
                "CLI did not write report.md after recovery",
                corrected,
            )
            success_report = success_report_path.read_text(encoding="utf-8")
            report_final_assertion = "Asserted text of #steps-title is '制作步骤'"
            require(
                report_final_assertion in success_report,
                "successful report does not confirm #steps-title contains 制作步骤",
                corrected,
            )

    print("配方失败现场检查通过：已核对失败信息、真实截图和修正版运行结果。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
