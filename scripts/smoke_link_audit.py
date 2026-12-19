#!/usr/bin/env python3
"""Exercise link auditing through the real CLI and a local HTTP fixture."""

from __future__ import annotations

import csv
import os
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
    "source_url",
    "link_text",
    "raw_href",
    "target_url",
    "final_url",
    "http_status",
    "status",
    "kind",
    "detail",
]


class LinkAuditFixtureHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/health":
            status = 200
            body = b"ok"
        elif self.path == "/valid":
            status = 200
            body = b"<!doctype html><title>Valid target</title>"
        else:
            status = 404
            body = b"<!doctype html><title>Missing target</title>"

        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, _format: str, *args: object) -> None:
        del args


@contextmanager
def serve_fixture() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), LinkAuditFixtureHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_port}"
    try:
        deadline = time.monotonic() + 5
        while True:
            try:
                with urlopen(f"{base_url}/health", timeout=1) as response:
                    if response.status != 200:
                        raise RuntimeError(
                            f"本地链接审计来源页返回 HTTP {response.status}"
                        )
                    response.read()
                break
            except URLError:
                if time.monotonic() >= deadline:
                    raise RuntimeError("等待本地链接审计服务启动超时")
                time.sleep(0.05)
        yield base_url
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def run_cli(source_url: str, output_dir: Path, profile_dir: Path) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    existing_python_path = environment.get("PYTHONPATH")
    environment["PYTHONPATH"] = (
        str(ROOT)
        if not existing_python_path
        else os.pathsep.join((str(ROOT), existing_python_path))
    )
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    try:
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "browser_pilot.cli",
                "check-links",
                source_url,
                "--out",
                str(output_dir),
                "--profile",
                str(profile_dir),
                "--timeout",
                "5000",
            ],
            cwd=ROOT,
            env=environment,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
            timeout=120,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("链接审计 CLI 超时") from exc

    output = result.stdout + result.stderr
    if result.returncode != 0:
        raise RuntimeError(
            f"链接审计 CLI 退出码为 {result.returncode}\n{output}"
        )
    return result


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def verify_csv(
    csv_path: Path, source_url: str, valid_url: str, missing_url: str
) -> None:
    require(csv_path.is_file(), f"CLI 未生成 CSV 清单：{csv_path}")
    try:
        with csv_path.open("r", encoding="utf-8-sig", newline="") as file:
            reader = csv.DictReader(file)
            require(
                reader.fieldnames == CSV_FIELDS,
                f"CSV 字段不符：预期 {CSV_FIELDS!r}，实际 {reader.fieldnames!r}",
            )
            rows = list(reader)
    except (OSError, csv.Error) as exc:
        raise RuntimeError(f"无法读取有效的链接审计 CSV：{exc}") from exc

    require(len(rows) == 2, f"CSV 应有 2 条链接记录，实际为 {len(rows)} 条")
    rows_by_text = {row["link_text"]: row for row in rows}
    require(
        set(rows_by_text) == {"有效目标", "失效目标"},
        f"CSV 链接文字不符：{set(rows_by_text)!r}",
    )

    valid = rows_by_text["有效目标"]
    require(valid["source_url"] == source_url, f"有效目标来源页不符：{valid!r}")
    require(valid["raw_href"] == valid_url, f"有效目标原始地址不符：{valid!r}")
    require(valid["target_url"] == valid_url, f"有效目标地址不符：{valid!r}")
    require(valid["final_url"] == valid_url, f"有效目标最终地址不符：{valid!r}")
    require(valid["http_status"] == "200", f"有效目标 HTTP 状态不符：{valid!r}")
    require(valid["status"] == "正常", f"有效目标检查结果不符：{valid!r}")

    missing = rows_by_text["失效目标"]
    require(missing["source_url"] == source_url, f"失效目标来源页不符：{missing!r}")
    require(missing["raw_href"] == missing_url, f"失效目标原始地址不符：{missing!r}")
    require(missing["target_url"] == missing_url, f"失效目标地址不符：{missing!r}")
    require(missing["final_url"] == missing_url, f"失效目标最终地址不符：{missing!r}")
    require(missing["http_status"] == "404", f"失效目标 HTTP 状态不符：{missing!r}")
    require(
        missing["status"] == "确认失效",
        f"失效目标检查结果不符：{missing!r}",
    )


def main() -> int:
    temporary_root = Path(os.environ.get("TMPDIR", tempfile.gettempdir()))
    with tempfile.TemporaryDirectory(
        prefix="browser-pilot-link-audit-", dir=temporary_root
    ) as temporary:
        workspace = Path(temporary)
        output_dir = workspace / "report"
        profile_dir = workspace / "profile"

        with serve_fixture() as base_url:
            valid_url = f"{base_url}/valid"
            missing_url = f"{base_url}/missing"
            source_path = workspace / "source.html"
            source_path.write_text(
                """<!doctype html>
                <html lang="zh-CN"><meta charset="utf-8">
                <title>链接审计烟测来源页</title>
                <body>
                  <a href="{valid_url}">有效目标</a>
                  <a href="{missing_url}">失效目标</a>
                </body></html>""".format(
                    valid_url=valid_url, missing_url=missing_url
                ),
                encoding="utf-8",
            )
            source_url = source_path.as_uri()
            result = run_cli(source_url, output_dir, profile_dir)
            require(
                "检查完成：来源页面 1 个，链接 2 条。" in result.stdout,
                f"CLI 输出未显示来源页和链接总数：\n{result.stdout}",
            )
            require(
                "需处理项目：1 条" in result.stdout,
                f"CLI 输出未显示 1 条需处理项目：\n{result.stdout}",
            )
            require(
                "状态统计：正常 1 条，确认失效 1 条" in result.stdout,
                f"CLI 输出未显示有效和失效状态统计：\n{result.stdout}",
            )
            require(
                (output_dir / "report.html").is_file(),
                "CLI 未生成 HTML 报告",
            )
            require(
                str(output_dir / "report.csv") in result.stdout,
                f"CLI 输出未显示 CSV 路径：\n{result.stdout}",
            )
            verify_csv(output_dir / "report.csv", source_url, valid_url, missing_url)

    print("链接审计烟测通过，已调用真实 CLI 和本地 HTTP 页面。")
    print("已核验有效目标、404 失效目标及 CSV 字段和内容。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
