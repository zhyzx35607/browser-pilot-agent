#!/usr/bin/env python3
"""Exercise page watches against a changing local website using real Chromium."""

from __future__ import annotations

import functools
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "page_watch" / "index.html"


class QuietNoCacheHandler(SimpleHTTPRequestHandler):
    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, _format: str, *args: object) -> None:
        pass


def cli_prefix() -> list[str]:
    uv = shutil.which("uv")
    if not uv:
        raise RuntimeError("uv is required to run this workspace's browser-pilot CLI")
    return [uv, "run", "--project", str(ROOT), "browser-pilot"]


def run_cli(prefix: list[str], args: list[str], env: dict[str, str], expected: int = 0) -> str:
    result = subprocess.run(
        prefix + args,
        check=False,
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    output = result.stdout + result.stderr
    if result.returncode != expected:
        raise RuntimeError(
            f"browser-pilot {' '.join(args)} exited {result.returncode}, "
            f"expected {expected}:\n{output}"
        )
    print(output, end="")
    return output


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def main() -> int:
    tmpdir = Path(os.environ.get("TMPDIR", "/tmp"))
    os.environ.setdefault("UV_PROJECT_ENVIRONMENT", str(tmpdir / "venv"))
    prefix = cli_prefix()
    with tempfile.TemporaryDirectory(prefix=".page-watch-smoke-", dir=ROOT) as temporary:
        work = Path(temporary)
        site = work / "site"
        site.mkdir()
        served_page = site / "index.html"
        baseline_page = EXAMPLE.read_text(encoding="utf-8")
        changed_page = (
            baseline_page.replace("$29.99", "$34.99")
            .replace("      <p>Limited-time offer.</p>\n", "")
            .replace(
                "      <p>Available today.</p>",
                "      <p>Available today.</p>\n      <p>New: free shipping.</p>",
            )
        )
        served_page.write_text(baseline_page, encoding="utf-8")

        handler = functools.partial(QuietNoCacheHandler, directory=str(site))
        server = ThreadingHTTPServer(("localhost", 0), handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://localhost:{server.server_port}/index.html"
            for _ in range(50):
                try:
                    with urlopen(url, timeout=1) as response:
                        if response.status == 200:
                            break
                except OSError:
                    time.sleep(0.1)
            else:
                raise RuntimeError("example web server did not become ready")

            env = os.environ.copy()
            env["BROWSER_PILOT_DATA_DIR"] = str(work / "data")
            env["BROWSER_PILOT_PROFILE"] = str(work / "profile")
            baseline_output = run_cli(
                prefix,
                [
                    "网页监控", "添加", "product-price", url,
                    "--选择器", "#watch-content",
                ],
                env,
            )
            require("$29.99" in baseline_output, "add did not show the initial price preview")

            unchanged_html = work / "unchanged.html"
            unchanged_markdown = work / "unchanged.md"
            unchanged_output = run_cli(
                prefix,
                [
                    "网页监控", "检查", "product-price",
                    "--报告", str(unchanged_html),
                ],
                env,
            )
            require("检查状态：内容未变化" in unchanged_output,
                    "first check did not match the saved page content")
            require(unchanged_html.is_file() and unchanged_markdown.is_file(),
                    "first check did not write both reports")

            served_page.write_text(changed_page, encoding="utf-8")
            report = work / "changed.html"
            markdown_report = work / "changed.md"
            changed_output = run_cli(
                prefix,
                [
                    "网页监控", "检查", "product-price",
                    "--报告", str(report),
                ],
                env,
            )
            require("检查状态：内容已变化" in changed_output,
                    "changed price was not detected")
            require("$29.99" in changed_output and "$34.99" in changed_output,
                    "terminal report did not show before and after text")
            terminal_added = changed_output.split("新增内容（", 1)[1].split(
                "删除内容（", 1
            )[0]
            terminal_deleted = changed_output.split("删除内容（", 1)[1].split(
                "变化内容（", 1
            )[0]
            terminal_changed = changed_output.split("变化内容（", 1)[1].split(
                "HTML 差异报告：", 1
            )[0]
            require("New: free shipping." in terminal_added,
                    "terminal additions did not show the added text")
            require("Limited-time offer." in terminal_deleted,
                    "terminal deletions did not show the deleted text")
            require("$29.99" in terminal_changed and "$34.99" in terminal_changed,
                    "terminal changes did not show the previous and current price")
            require(report.is_file() and markdown_report.is_file(),
                    "HTML and Markdown change reports were not written")
            report_html = report.read_text(encoding="utf-8")
            report_markdown = markdown_report.read_text(encoding="utf-8")
            for content, label in (
                (report_html, "HTML"),
                (report_markdown, "Markdown"),
            ):
                require(url in content, f"{label} report did not include the page URL")
                check_time = re.search(r"本次检查时间：([^\s<]+)", content)
                require(check_time is not None, f"{label} report did not include the check time")
                parsed_check_time = datetime.fromisoformat(check_time.group(1))
                require(
                    parsed_check_time.tzinfo is not None,
                    f"{label} report did not include a timezone-aware check time",
                )
            require("新增" in report_html and "删除" in report_html,
                    "HTML report did not distinguish additions and deletions")
            require("### 新增" in report_markdown and "### 删除" in report_markdown,
                    "Markdown report did not distinguish additions and deletions")
            html_added = report_html.split("<h3>新增</h3>", 1)[1].split(
                "</section>", 1
            )[0]
            html_deleted = report_html.split("<h3>删除</h3>", 1)[1].split(
                "</section>", 1
            )[0]
            html_changed = report_html.split("<h3>变化</h3>", 1)[1].split(
                "</section>", 1
            )[0]
            markdown_added = report_markdown.split("### 新增", 1)[1].split(
                "### 删除", 1
            )[0]
            markdown_deleted = report_markdown.split("### 删除", 1)[1].split(
                "### 变化", 1
            )[0]
            markdown_changed = report_markdown.split("### 变化", 1)[1].split(
                "## 检查前基准", 1
            )[0]
            require("New: free shipping." in html_added,
                    "HTML additions section did not show the added text")
            require("Limited-time offer." in html_deleted,
                    "HTML deletions section did not show the deleted text")
            require("New: free shipping." in markdown_added,
                    "Markdown additions section did not show the added text")
            require("Limited-time offer." in markdown_deleted,
                    "Markdown deletions section did not show the deleted text")
            require("$29.99" in html_changed and "$34.99" in html_changed,
                    "HTML changes section did not show the previous and current price")
            require("$29.99" in markdown_changed and "$34.99" in markdown_changed,
                    "Markdown changes section did not show the previous and current price")
            print("Page watch smoke completed: two real checks and HTML/Markdown text differences.")
        finally:
            server.shutdown()
            thread.join(timeout=5)
            server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
