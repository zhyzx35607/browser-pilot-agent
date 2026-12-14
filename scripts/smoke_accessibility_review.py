#!/usr/bin/env python3
"""启动本地无障碍示例页，并验证 CLI 生成的 HTML/CSV 报告。"""

from __future__ import annotations

import argparse
import csv
import html
import os
import socket
import subprocess
import sys
import tempfile
import time
from html.parser import HTMLParser
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_DIR = ROOT / "examples" / "accessibility_review"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out", type=Path,
        default=Path(os.environ.get("TMPDIR", tempfile.gettempdir()))
        / "browser-pilot-accessibility-report-smoke/report.html",
        help="HTML 报告输出路径（同时生成 CSV）",
    )
    args = parser.parse_args()

    cli_prefix = [sys.executable, "-m", "browser_pilot.cli"]

    output = args.out.expanduser()
    if not output.is_absolute():
        output = ROOT / output
    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    html_path = output.with_suffix(".html")
    csv_path = output.with_suffix(".csv")

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    server = subprocess.Popen(
        [
            sys.executable, "-m", "http.server", str(port),
            "--bind", "127.0.0.1", "--directory", str(FIXTURE_DIR),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        base_url = f"http://127.0.0.1:{port}"
        for _ in range(50):
            if server.poll() is not None:
                raise RuntimeError("本地示例网页服务在启动前退出")
            try:
                with urlopen(f"{base_url}/fixture.html", timeout=1) as response:
                    if response.status == 200:
                        break
            except OSError:
                time.sleep(0.1)
        else:
            raise RuntimeError("本地示例网页服务未能启动")

        with tempfile.TemporaryDirectory(prefix="accessibility-profile-") as profile:
            command_args = [
                f"{base_url}/fixture.html", "--severity", "all",
                "--out", str(output), "--profile", profile,
            ]
            result = subprocess.run(
                cli_prefix + ["accessibility-report", *command_args],
                cwd=ROOT, capture_output=True, text=True,
            )
            result.check_returncode()

        if not html_path.is_file() or html_path.stat().st_size == 0:
            raise RuntimeError(f"未生成 HTML 报告：{html_path}")
        if not csv_path.is_file() or csv_path.stat().st_size == 0:
            raise RuntimeError(f"未生成 CSV 清单：{csv_path}")

        with csv_path.open(encoding="utf-8-sig", newline="") as report_file:
            reader = csv.DictReader(report_file)
            rows = list(reader)
            fields = set(reader.fieldnames or ())
        required_fields = {"issue", "selector", "region", "region_label", "help"}
        if not required_fields.issubset(fields):
            raise RuntimeError("CSV 清单缺少问题、定位、区域或修复建议字段")

        fixture_ids = _fixture_ids(FIXTURE_DIR / "fixture.html")
        expected_targets = {
            "missing-image-alt": {"missing-alt"},
            "unnamed-control": {"unnamed-button", "unnamed-input"},
            "low-contrast": {"low-contrast", "contrast-on-white"},
        }
        rows_by_issue: dict[str, list[dict[str, str]]] = {}
        for row in rows:
            rows_by_issue.setdefault(row.get("issue", ""), []).append(row)
        for issue, element_ids in expected_targets.items():
            issue_rows = rows_by_issue.get(issue, [])
            missing_targets = {
                element_id
                for element_id in element_ids
                if element_id not in fixture_ids
                or not any(f"#{element_id}" in row.get("selector", "") for row in issue_rows)
            }
            if missing_targets:
                targets = ", ".join(f"#{element_id}" for element_id in sorted(missing_targets))
                raise RuntimeError(f"{issue} 未定位到示例元素：{targets}")

        expected_hints = {
            "missing-image-alt": "为有意义的图片添加准确的 alt",
            "unnamed-control": "添加关联的 <label>",
            "low-contrast": "提高文字与背景的颜色对比度",
        }
        for issue, hint in expected_hints.items():
            issue_rows = rows_by_issue.get(issue, [])
            if not issue_rows or not all(hint in row.get("help", "") for row in issue_rows):
                raise RuntimeError(f"{issue} 缺少预期的修复建议：{hint}")

        html_report = html_path.read_text(encoding="utf-8")
        required_html = (
            'id="issue-filter"',
            "按问题类型筛选",
            '<section class="table-wrap region-section" role="region"',
            '<h2 class="region-heading">',
            "主内容区",
        )
        missing_html = [marker for marker in required_html if marker not in html_report]
        if missing_html:
            raise RuntimeError(f"HTML 报告缺少类型筛选或区域分组：{', '.join(missing_html)}")
        for issue in expected_targets:
            if f'data-issue="{issue}"' not in html_report:
                raise RuntimeError(f"HTML 报告缺少问题类型筛选项：{issue}")
        for element_ids in expected_targets.values():
            for element_id in element_ids:
                if f"#{element_id}" not in html_report:
                    raise RuntimeError(f"HTML 报告缺少元素定位：#{element_id}")
        for hint in expected_hints.values():
            if html.escape(hint) not in html_report:
                raise RuntimeError(f"HTML 报告缺少修复建议：{hint}")

        print(f"可访问性检查烟测通过：共 {len(rows)} 条，HTML {html_path}，CSV {csv_path}")
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()
    return 0


def _fixture_ids(path: Path) -> set[str]:
    class IdCollector(HTMLParser):
        def __init__(self) -> None:
            super().__init__()
            self.ids: set[str] = set()

        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            for name, value in attrs:
                if name == "id" and value:
                    self.ids.add(value)

    parser = IdCollector()
    parser.feed(path.read_text(encoding="utf-8"))
    return parser.ids


if __name__ == "__main__":
    raise SystemExit(main())
