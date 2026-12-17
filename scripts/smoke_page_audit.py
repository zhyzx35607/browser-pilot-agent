#!/usr/bin/env python3
"""Exercise URL auditing through the real CLI and local Chromium pages."""

from __future__ import annotations

import csv
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
CSV_FIELDS = [
    "url",
    "status",
    "http_status",
    "final_url",
    "title",
    "error",
    "duration_ms",
]
OK_TITLE = "Smoke 页面审计成功"
SLOW_TITLE = "Smoke 延迟页面审计成功"
MISSING_TITLE = "Smoke 页面审计 404"
SLOW_PAGE_DELAY_SECONDS = 0.4


class AuditFixtureHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/slow":
            time.sleep(SLOW_PAGE_DELAY_SECONDS)

        pages = {
            "/ok": (200, OK_TITLE),
            "/slow": (200, SLOW_TITLE),
            "/missing": (404, MISSING_TITLE),
        }
        status, title = pages.get(self.path, (404, MISSING_TITLE))
        page = (
            "<!doctype html><html lang='zh-CN'><meta charset='utf-8'>"
            f"<title>{title}</title><main>{title}</main></html>"
        ).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(page)))
        self.end_headers()
        self.wfile.write(page)

    def log_message(self, _format: str, *args: object) -> None:
        del args


@contextmanager
def serve_fixture() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), AuditFixtureHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_port}"
    try:
        deadline = time.monotonic() + 5
        while True:
            try:
                with urlopen(f"{base_url}/ok", timeout=1) as response:
                    if response.status != 200:
                        raise RuntimeError(
                            f"本地页面审计样例返回 HTTP {response.status}"
                        )
                    response.read()
                break
            except URLError:
                if time.monotonic() >= deadline:
                    raise RuntimeError("等待本地页面审计样例启动超时")
                time.sleep(0.05)
        yield base_url
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def run_cli(*arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    project_path = str(ROOT)
    existing_python_path = environment.get("PYTHONPATH")
    environment["PYTHONPATH"] = (
        project_path
        if not existing_python_path
        else os.pathsep.join((project_path, existing_python_path))
    )
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run(
        [sys.executable, "-m", "browser_pilot.cli", *arguments],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=120,
    )


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def verify_results(
    result: subprocess.CompletedProcess[str],
    csv_path: Path,
    expected_urls: dict[str, tuple[str, str, str]],
) -> None:
    output = result.stdout + result.stderr
    require(
        result.returncode == 0,
        f"页面审计 CLI 退出码为 {result.returncode}：\n{output}",
    )
    require(csv_path.is_file(), f"CLI 未生成 CSV 文件：{csv_path}")
    require(str(csv_path) in output, f"终端结果未显示 CSV 路径：\n{output}")
    require(
        "检查完成：3 个网址，正常 2 个，失败 1 个。" in output,
        f"终端汇总未体现成功和失败数量：\n{output}",
    )

    try:
        with csv_path.open("r", encoding="utf-8-sig", newline="") as file:
            reader = csv.DictReader(file)
            require(
                reader.fieldnames == CSV_FIELDS,
                f"CSV 字段不符：预期 {CSV_FIELDS!r}，实际 {reader.fieldnames!r}",
            )
            rows = list(reader)
    except (OSError, csv.Error) as exc:
        raise RuntimeError(f"无法读取有效的页面审计 CSV：{exc}") from exc

    require(len(rows) == len(expected_urls), f"CSV 记录数不符：{len(rows)}")
    rows_by_url = {row["url"]: row for row in rows}
    require(
        set(rows_by_url) == set(expected_urls),
        f"CSV 网址与输入不符：{set(rows_by_url)!r}",
    )

    for url, (status, http_status, title) in expected_urls.items():
        row = rows_by_url[url]
        require(row["status"] == status, f"CSV 页面状态不符：{row!r}")
        require(row["http_status"] == http_status, f"CSV HTTP 状态不符：{row!r}")
        require(row["final_url"] == url, f"CSV 最终地址不符：{row!r}")
        require(row["title"] == title, f"CSV 页面标题不符：{row!r}")
        require(row["duration_ms"].isdigit(), f"CSV 加载耗时缺失或无效：{row!r}")

        line = next((item for item in output.splitlines() if url in item), "")
        expected_status_output = "[正常]" if status == "正常" else "[失败]"
        require(
            expected_status_output in line,
            f"终端未显示 {url} 的成功/失败状态：\n{output}",
        )
        require(f"HTTP {http_status}" in line, f"终端未显示 HTTP {http_status}：\n{line}")
        require(f"标题：{title}" in line, f"终端未显示页面标题：\n{line}")
        duration_match = re.search(r"加载耗时：(\d+) 毫秒", line)
        require(duration_match is not None, f"终端未显示页面加载耗时：\n{line}")
        require(
            duration_match.group(1) == row["duration_ms"],
            f"终端耗时与 CSV 不一致：{line!r}，{row!r}",
        )

        if status == "失败":
            require(
                "失败原因：HTTP 404" in line,
                f"终端失败行未显示 HTTP 404 原因：\n{line}",
            )
            require(row["error"] == "HTTP 404", f"CSV 失败原因不符：{row!r}")
        else:
            require(not row["error"].strip(), f"成功页面不应包含错误信息：{row!r}")


def main() -> int:
    temporary_root = Path(
        os.environ.get("TMPDIR") or tempfile.gettempdir()
    ).expanduser()
    with tempfile.TemporaryDirectory(
        prefix="browser-pilot-page-audit-", dir=temporary_root
    ) as temporary:
        workspace = Path(temporary)
        csv_path = (workspace / "page-audit.csv").resolve()
        profile_path = workspace / "profile"

        with serve_fixture() as base_url:
            ok_url = f"{base_url}/ok"
            slow_url = f"{base_url}/slow"
            missing_url = f"{base_url}/missing"
            result = run_cli(
                "audit-urls",
                ok_url,
                slow_url,
                missing_url,
                "--csv",
                str(csv_path),
                "--profile",
                str(profile_path),
                "--timeout",
                "5000",
            )
            verify_results(
                result,
                csv_path,
                {
                    ok_url: ("正常", "200", OK_TITLE),
                    slow_url: ("正常", "200", SLOW_TITLE),
                    missing_url: ("失败", "404", MISSING_TITLE),
                },
            )

            with csv_path.open("r", encoding="utf-8-sig", newline="") as file:
                rows_by_url = {row["url"]: row for row in csv.DictReader(file)}
            slow_duration = int(rows_by_url[slow_url]["duration_ms"])
            require(
                slow_duration >= int(SLOW_PAGE_DELAY_SECONDS * 1000),
                f"延迟页面记录的加载耗时过短：{slow_duration} 毫秒",
            )

        print("页面审计 smoke 通过：真实 CLI 与本地 Chromium 页面均已验证。")
        print("已核验标题、HTTP 状态、加载耗时，以及 404 失败原因输出。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
