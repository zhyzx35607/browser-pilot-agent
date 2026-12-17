#!/usr/bin/env python3
"""Exercise URL auditing through the real CLI and a local Chromium fixture."""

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
NORMAL_TITLE = "Smoke 正常页面"
REDIRECT_TITLE = "Smoke 重定向目标页面"
ERROR_TITLE = "Smoke 404 页面"


class AuditFixtureHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/redirect-target")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        pages = {
            "/normal": (200, NORMAL_TITLE),
            "/redirect-target": (200, REDIRECT_TITLE),
            "/missing": (404, ERROR_TITLE),
        }
        status, title = pages.get(self.path, (404, ERROR_TITLE))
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
                with urlopen(f"{base_url}/normal", timeout=1) as response:
                    if response.status != 200:
                        raise RuntimeError(
                            f"本地 URL 审计样例返回 HTTP {response.status}"
                        )
                    response.read()
                break
            except URLError:
                if time.monotonic() >= deadline:
                    raise RuntimeError("等待本地 URL 审计样例启动超时")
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


def require_status_count(output: str, status: str, count: int) -> None:
    count_text = str(count)
    status_count = re.search(
        rf"{re.escape(status)}[^\d\n]{{0,12}}{count_text}(?!\d)", output
    )
    count_status = re.search(
        rf"(?<!\d){count_text}[^\d\n]{{0,12}}{re.escape(status)}", output
    )
    require(
        status_count is not None or count_status is not None,
        f"终端结果未体现 {status} {count} 条：\n{output}",
    )


def verify_results(
    result: subprocess.CompletedProcess[str],
    csv_path: Path,
    normal_url: str,
    redirect_url: str,
    redirect_final_url: str,
    missing_url: str,
) -> None:
    output = result.stdout + result.stderr
    require(
        result.returncode in {0, 1},
        f"URL 审计 CLI 退出码为 {result.returncode}：\n{output}",
    )
    require(csv_path.is_file(), f"CLI 未生成 CSV 文件：{csv_path}")
    require(str(csv_path) in output, f"终端结果未显示 CSV 路径：\n{output}")
    require_status_count(output, "正常", 2)
    require_status_count(output, "失败", 1)

    try:
        with csv_path.open("r", encoding="utf-8-sig", newline="") as file:
            reader = csv.DictReader(file)
            require(
                reader.fieldnames == CSV_FIELDS,
                f"CSV 字段不符：预期 {CSV_FIELDS!r}，实际 {reader.fieldnames!r}",
            )
            rows = list(reader)
    except (OSError, csv.Error) as exc:
        raise RuntimeError(f"无法读取有效的 URL 审计 CSV：{exc}") from exc

    require(len(rows) == 3, f"CSV 应有 3 条审计记录，实际为 {len(rows)} 条")
    rows_by_url = {row["url"]: row for row in rows}
    require(
        set(rows_by_url) == {normal_url, redirect_url, missing_url},
        f"CSV 网址与输入不符：{set(rows_by_url)!r}",
    )

    normal = rows_by_url[normal_url]
    require(normal["status"] == "正常", f"正常网址状态不符：{normal!r}")
    require(normal["http_status"] == "200", f"正常网址 HTTP 状态不符：{normal!r}")
    require(normal["final_url"] == normal_url, f"正常网址最终地址不符：{normal!r}")
    require(normal["title"] == NORMAL_TITLE, f"正常网址标题不符：{normal!r}")
    require(not normal["error"].strip(), f"正常网址不应包含错误信息：{normal!r}")

    redirected = rows_by_url[redirect_url]
    require(redirected["status"] == "正常", f"重定向网址状态不符：{redirected!r}")
    require(
        redirected["http_status"] == "200",
        f"重定向网址最终 HTTP 状态不符：{redirected!r}",
    )
    require(
        redirected["final_url"] == redirect_final_url,
        f"重定向最终地址不符：{redirected!r}",
    )
    require(redirected["title"] == REDIRECT_TITLE, f"重定向页面标题不符：{redirected!r}")
    require(not redirected["error"].strip(), f"重定向网址不应包含错误信息：{redirected!r}")

    missing = rows_by_url[missing_url]
    require(missing["status"] == "失败", f"404 网址状态不符：{missing!r}")
    require(missing["http_status"] == "404", f"404 网址 HTTP 状态不符：{missing!r}")
    require(missing["final_url"] == missing_url, f"404 网址最终地址不符：{missing!r}")
    require(missing["title"] == ERROR_TITLE, f"404 页面标题不符：{missing!r}")
    require(bool(missing["error"].strip()), f"404 错误行缺少错误信息：{missing!r}")

    for row in rows:
        require(
            row["duration_ms"].isdigit(),
            f"加载耗时缺失或无效：{row!r}",
        )
        line = next((item for item in output.splitlines() if row["url"] in item), "")
        duration_match = re.search(r"加载耗时：(\d+) 毫秒", line)
        require(duration_match is not None, f"终端未显示加载耗时：\n{line}")
        require(
            duration_match.group(1) == row["duration_ms"],
            f"终端耗时与 CSV 不一致：{line!r}，{row!r}",
        )


def main() -> int:
    temporary_root = Path(os.environ.get("TMPDIR", tempfile.gettempdir()))
    with tempfile.TemporaryDirectory(
        prefix="browser-pilot-url-audit-", dir=temporary_root
    ) as temporary:
        workspace = Path(temporary)
        csv_path = (workspace / "url-audit.csv").resolve()
        profile_path = workspace / "profile"

        with serve_fixture() as base_url:
            normal_url = f"{base_url}/normal"
            redirect_url = f"{base_url}/redirect"
            redirect_final_url = f"{base_url}/redirect-target"
            missing_url = f"{base_url}/missing"
            result = run_cli(
                "audit-urls",
                normal_url,
                redirect_url,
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
                normal_url,
                redirect_url,
                redirect_final_url,
                missing_url,
            )

        print("URL 审计冒烟测试通过，已使用本地 HTTP 页面和真实 Chromium。")
        print("已核验正常访问、重定向、404 失败及终端汇总、CSV 字段与内容。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
