#!/usr/bin/env python3
"""Exercise text change summaries against two real local pages in Chromium."""

from __future__ import annotations

import functools
import os
import subprocess
import tempfile
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]


class QuietHandler(SimpleHTTPRequestHandler):
    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, _format: str, *args: object) -> None:
        pass


def wait_for_page(url: str) -> None:
    for _ in range(50):
        try:
            with urlopen(url, timeout=1) as response:
                if response.status == 200:
                    return
        except OSError:
            time.sleep(0.1)
    raise RuntimeError(f"local fixture page did not become ready: {url}")


def report_text(output: Path) -> str:
    if not output.exists():
        return ""
    if output.is_file():
        try:
            return output.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            return ""
    parts: list[str] = []
    for path in output.rglob("*"):
        if path.is_file():
            try:
                parts.append(path.read_text(encoding="utf-8"))
            except UnicodeDecodeError:
                continue
    return "\n".join(parts)


def require(condition: bool, message: str, output: str) -> None:
    if not condition:
        raise RuntimeError(f"{message}\nCLI output and report:\n{output}")


def main() -> int:
    temporary_root = Path(os.environ.get("TMPDIR", tempfile.gettempdir())).expanduser().resolve()
    if not temporary_root.is_dir() or not os.access(temporary_root, os.W_OK):
        raise RuntimeError(f"TMPDIR must be an existing writable directory: {temporary_root}")

    environment = os.environ.copy()
    environment["TMPDIR"] = str(temporary_root)
    environment["UV_PROJECT_ENVIRONMENT"] = str(temporary_root / "venv")
    environment["UV_CACHE_DIR"] = str(temporary_root / "uv-cache")
    with tempfile.TemporaryDirectory(prefix="browser-pilot-page-change-", dir=temporary_root) as temporary:
        work = Path(temporary)
        environment["BROWSER_PILOT_PROFILE"] = str(work / "browser-profile")
        site = work / "site"
        site.mkdir()
        (site / "before.html").write_text(
            """<!doctype html><html><body><main id="summary">
<p>Stable: the standard plan is available.</p>
<p>Removed: legacy shipping is free.</p>
<p>Price: $10 per month.</p>
</main></body></html>""",
            encoding="utf-8",
        )
        (site / "after.html").write_text(
            """<!doctype html><html><body><main id="summary">
<p>Stable: the standard plan is available.</p>
<p>Added: free returns this week.</p>
<p>Price: $15 per month.</p>
</main></body></html>""",
            encoding="utf-8",
        )

        handler = functools.partial(QuietHandler, directory=str(site))
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base_url = f"http://127.0.0.1:{server.server_port}"
            before_url = f"{base_url}/before.html"
            after_url = f"{base_url}/after.html"
            wait_for_page(before_url)
            wait_for_page(after_url)

            output = work / "report.html"
            command = [
                "uv",
                "run",
                "--project",
                str(ROOT),
                "browser-pilot",
                "compare-text",
                before_url,
                after_url,
                "--selector",
                "#summary",
                "--out",
                str(output),
            ]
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
            actual_output = result.stdout + result.stderr
            print(actual_output, end="", flush=True)
            if result.returncode:
                raise RuntimeError(
                    f"browser-pilot compare-text exited {result.returncode}:\n{actual_output}"
                )
            require(output.is_file(), "HTML summary report was not created", actual_output)
            markdown_output = output.with_suffix(".md")
            require(
                markdown_output.is_file(),
                "Markdown summary report was not created",
                actual_output,
            )

            combined = actual_output + "\n" + report_text(output)
            for text, label in (
                ("前一版本页面", "before-page context"),
                ("后一版本页面", "after-page context"),
            ):
                require(text in combined, f"summary omitted {label}", combined)
            for text, label in (
                ("新增内容（1 段）", "added change count"),
                ("+ Added: free returns this week.", "added content"),
                (
                    "上下文：前文：Stable: the standard plan is available.；后文：Price: $15 per month.",
                    "added content context",
                ),
                ("删除内容（1 段）", "deleted change count"),
                ("- Removed: legacy shipping is free.", "deleted content"),
                (
                    "上下文：前文：Stable: the standard plan is available.；后文：Price: $10 per month.",
                    "deleted content context",
                ),
                ("变化内容（1 处）", "modified change count"),
                ("- Price: $10 per month.", "previous modified value"),
                ("+ Price: $15 per month.", "current modified value"),
                (
                    "原文上下文：前文：Removed: legacy shipping is free.",
                    "previous modified context",
                ),
                (
                    "新文上下文：前文：Added: free returns this week.",
                    "current modified context",
                ),
            ):
                require(text in actual_output, f"summary omitted {label}", actual_output)

            report_contents = report_text(output)
            for text, label in (
                ("Added: free returns this week.", "added content in report"),
                ("Removed: legacy shipping is free.", "deleted content in report"),
                ("Price: $10 per month.", "previous modified value in report"),
                ("Price: $15 per month.", "current modified value in report"),
                (
                    "上下文：前文：Stable: the standard plan is available.",
                    "context in report",
                ),
            ):
                require(text in report_contents, f"report omitted {label}", report_contents)

            unchanged_output = work / "unchanged.html"
            unchanged_command = [
                "uv",
                "run",
                "--project",
                str(ROOT),
                "browser-pilot",
                "compare-text",
                before_url,
                before_url,
                "--selector",
                "#summary",
                "--out",
                str(unchanged_output),
            ]
            unchanged_result = subprocess.run(
                unchanged_command,
                cwd=ROOT,
                env=environment,
                check=False,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=120,
            )
            unchanged_cli_output = unchanged_result.stdout + unchanged_result.stderr
            print(unchanged_cli_output, end="", flush=True)
            if unchanged_result.returncode:
                raise RuntimeError(
                    "browser-pilot compare-text exited "
                    f"{unchanged_result.returncode} for identical pages:\n"
                    f"{unchanged_cli_output}"
                )
            require(
                unchanged_output.is_file(),
                "HTML report for identical pages was not created",
                unchanged_cli_output,
            )
            unchanged_report = report_text(unchanged_output)
            require(
                "没有文字变化" in unchanged_report,
                "identical pages were not explicitly reported as unchanged",
                unchanged_cli_output + "\n" + unchanged_report,
            )
            require(
                unchanged_output.with_suffix(".md").is_file(),
                "Markdown report for identical pages was not created",
                unchanged_cli_output,
            )
            for text in ("新增内容（0 段）", "删除内容（0 段）", "变化内容（0 处）"):
                require(
                    text in unchanged_cli_output,
                    f"CLI did not report an empty {text}",
                    unchanged_cli_output,
                )

            print(
                "网页变化摘要烟测完成：已验证新增、删除、修改及无变化结果。"
            )
        finally:
            server.shutdown()
            thread.join(timeout=5)
            server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
