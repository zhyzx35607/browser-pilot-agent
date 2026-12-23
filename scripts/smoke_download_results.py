#!/usr/bin/env python3
"""用正式配方入口和真实 Chromium 验证浏览器下载记录。"""

from __future__ import annotations

import importlib.metadata
import json
import os
import platform
import shlex
import socket
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright


PROJECT_ROOT = Path(__file__).resolve().parents[1]
FIRST_CONTENT = b"team,amount\nNorth,17\n"
SECOND_CONTENT = b"team,amount\nSouth,23\n"
COOKIE_VALUE = "recipe-download-smoke-cookie-secret"
AUTHORIZATION_VALUE = "Bearer recipe-download-smoke-auth-secret"
URL_TOKEN = "recipe-download-smoke-url-secret"


class DownloadFixtureHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/":
            body = (
                "<!doctype html><html lang='zh-CN'><meta charset='utf-8'>"
                "<title>配方下载烟测</title><body><main><h1>配方下载烟测</h1>"
                "<a id='north' href='/north/report.csv?token="
                f"{URL_TOKEN}'>北区报表</a>"
                "<a id='south' href='/south/report.csv?token="
                f"{URL_TOKEN}'>南区报表</a>"
                "</main><script>fetch('/auth-probe', {headers: {"
                f"'Authorization': '{AUTHORIZATION_VALUE}'"
                "}});</script></body></html>"
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Set-Cookie", f"recipe-smoke={COOKIE_VALUE}; HttpOnly; SameSite=Lax")
            self._send_body("text/html; charset=utf-8", body)
        elif path == "/auth-probe":
            self.server.fixture_state["authorization_seen"] = (
                self.headers.get("Authorization") == AUTHORIZATION_VALUE
            )
            self.send_response(204)
            self.end_headers()
        elif path == "/north/report.csv":
            self._record_cookie()
            self._attachment(FIRST_CONTENT)
        elif path == "/south/report.csv":
            self._record_cookie()
            self._attachment(SECOND_CONTENT)
        elif path == "/broken/report.csv":
            self._record_cookie()
            self._truncated_attachment()
        elif path == "/empty":
            body = (
                "<!doctype html><html lang='zh-CN'><meta charset='utf-8'>"
                "<title>无附件页面</title><body><h1>无附件页面</h1></body></html>"
            ).encode("utf-8")
            self._send_body("text/html; charset=utf-8", body)
        elif path == "/failure":
            body = (
                "<!doctype html><html lang='zh-CN'><meta charset='utf-8'>"
                "<title>失败下载页面</title><body>"
                "<a id='broken' href='/broken/report.csv?token="
                f"{URL_TOKEN}'>故障报表</a>"
                "</body></html>"
            ).encode("utf-8")
            self._send_body("text/html; charset=utf-8", body)
        else:
            self.send_error(404)

    def _record_cookie(self) -> None:
        cookie = self.headers.get("Cookie", "")
        if f"recipe-smoke={COOKIE_VALUE}" in cookie:
            self.server.fixture_state["cookie_seen"] = True

    def _attachment(self, content: bytes) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition", 'attachment; filename="report.csv"')
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def _truncated_attachment(self) -> None:
        partial_content = b"team,amount\nIncomplete"
        self.send_response(200)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition", 'attachment; filename="report.csv"')
        self.send_header("Content-Length", str(len(partial_content) + 128))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(partial_content)
        self.wfile.flush()
        self.server.fixture_state["truncated_response_sent"] = True
        self.close_connection = True
        try:
            self.connection.shutdown(socket.SHUT_WR)
        except OSError:
            pass

    def _send_body(self, content_type: str, body: bytes) -> None:
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        del format, args


def run_recipe(recipe_path: Path, output_dir: Path) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    project_paths = [str(PROJECT_ROOT)]
    if environment.get("PYTHONPATH"):
        project_paths.append(environment["PYTHONPATH"])
    environment["PYTHONPATH"] = os.pathsep.join(project_paths)
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    command = recipe_command(recipe_path, output_dir)
    return subprocess.run(
        command,
        cwd=PROJECT_ROOT,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=120,
    )


def recipe_command(recipe_path: Path, output_dir: Path) -> list[str]:
    return [
        sys.executable,
        "-m",
        "browser_pilot.cli",
        "recipe",
        "replay",
        str(recipe_path),
        "--out",
        str(output_dir),
    ]


def browser_environment() -> dict[str, str]:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            chromium_version = browser.version
        finally:
            browser.close()
        executable_path = playwright.chromium.executable_path
    return {
        "python": sys.version.split()[0],
        "python_executable": sys.executable,
        "playwright": importlib.metadata.version("playwright"),
        "browser_engine": "Chromium",
        "browser_version": chromium_version,
        "browser_executable": executable_path,
        "headless": "true",
        "platform": platform.platform(),
    }


def write_recipe(path: Path, name: str, steps: list[dict[str, object]]) -> None:
    path.write_text(
        json.dumps({"name": name, "steps": steps}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def require(
    condition: bool,
    message: str,
    result: subprocess.CompletedProcess[str] | None = None,
) -> None:
    if condition:
        return
    if result is not None:
        message += f"\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    raise AssertionError(message)


def read_run_record(output_dir: Path) -> tuple[dict[str, object], Path]:
    run_directories = list((output_dir / "runs").iterdir())
    require(len(run_directories) == 1, f"运行目录数量不正确：{run_directories!r}")
    record_path = run_directories[0] / "run.json"
    require(record_path.is_file(), f"运行记录不存在：{record_path}")
    return json.loads(record_path.read_text(encoding="utf-8")), record_path


def scenario_evidence(
    recipe_path: Path,
    output_dir: Path,
    result: subprocess.CompletedProcess[str],
    record: dict[str, object],
    record_path: Path,
    disk_files: list[dict[str, object]],
) -> dict[str, object]:
    return {
        "official_entry_command": shlex.join(recipe_command(recipe_path, output_dir)),
        "exit_code": result.returncode,
        "stdout": result.stdout.rstrip(),
        "stderr": result.stderr.rstrip(),
        "run_record_path": str(record_path.resolve()),
        "run_record": record,
        "disk_files": disk_files,
    }


def assert_no_sensitive_output(
    result: subprocess.CompletedProcess[str],
    output_dir: Path,
    download_urls: list[str],
) -> None:
    visible_output = result.stdout + result.stderr
    recorded_output = "\n".join(
        path.read_text(encoding="utf-8")
        for path in output_dir.rglob("*")
        if path.is_file() and path.suffix.lower() in {".json", ".md", ".csv"}
    )
    combined = visible_output + "\n" + recorded_output
    forbidden_values = [
        COOKIE_VALUE,
        AUTHORIZATION_VALUE,
        URL_TOKEN,
        *download_urls,
    ]
    for value in forbidden_values:
        require(value not in combined, f"输出或运行记录泄露了敏感值：{value!r}", result)
    lowered = combined.casefold()
    require("authorization:" not in lowered, "输出或运行记录包含认证头", result)
    require("cookie:" not in lowered, "输出或运行记录包含 Cookie 头", result)


def main() -> int:
    environment = browser_environment()
    server = ThreadingHTTPServer(("127.0.0.1", 0), DownloadFixtureHandler)
    server.fixture_state = {
        "authorization_seen": False,
        "cookie_seen": False,
        "truncated_response_sent": False,
    }
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        base_url = f"http://127.0.0.1:{server.server_address[1]}"
        multi_urls = [
            f"{base_url}/north/report.csv?token={URL_TOKEN}",
            f"{base_url}/south/report.csv?token={URL_TOKEN}",
        ]
        failure_urls = [f"{base_url}/broken/report.csv?token={URL_TOKEN}"]
        temp_root = os.environ.get("TMPDIR")
        with tempfile.TemporaryDirectory(
            prefix="browser-pilot-recipe-download-", dir=temp_root
        ) as temporary_directory:
            workspace = Path(temporary_directory)
            multi_output = workspace / "multiple"
            empty_output = workspace / "none"
            failure_output = workspace / "failure"

            multi_recipe = workspace / "multiple.yaml"
            write_recipe(
                multi_recipe,
                "download-results-smoke",
                [
                    {"navigate": {"url": base_url + "/"}},
                    {"click": {"selector": "#north", "expect_download": True}},
                    {"click": {"selector": "#south", "expect_download": True}},
                ],
            )
            multiple = run_recipe(multi_recipe, multi_output)
            require(multiple.returncode == 0, "同名附件配方执行失败", multiple)
            multiple_record, _ = read_run_record(multi_output)
            require(multiple_record.get("status") == "success", "同名附件运行状态不成功")
            downloads = multiple_record.get("downloads")
            require(isinstance(downloads, list) and len(downloads) == 2, f"应记录两个附件：{downloads!r}")
            require(multiple_record.get("download_status") == "completed", "同名附件状态应为 completed")
            expected_files = {
                "report.csv": FIRST_CONTENT,
                "report_2.csv": SECOND_CONTENT,
            }
            saved_names: set[str] = set()
            multiple_disk_files: list[dict[str, object]] = []
            for download in downloads:
                require(isinstance(download, dict), f"附件记录格式无效：{download!r}")
                saved_path = download.get("path")
                require(isinstance(saved_path, str) and saved_path, f"运行记录缺少归档路径：{download!r}")
                archived_file = multi_output / "runs" / multiple_record["run_id"] / saved_path
                saved_name = Path(saved_path).name
                expected_content = expected_files.get(saved_name)
                require(expected_content is not None, f"同名附件保存名不符合预期：{download!r}")
                require(download.get("filename") == saved_name, f"附件文件名与归档路径不一致：{download!r}")
                require(download.get("status") == "completed", f"附件没有成功保存：{download!r}")
                require(download.get("bytes") == len(expected_content), f"附件字节数不正确：{download!r}")
                require(archived_file.is_file(), f"归档附件不存在：{archived_file}")
                require(archived_file.read_bytes() == expected_content, f"附件内容不匹配：{archived_file}")
                root_file = multi_output / saved_name
                require(root_file.is_file(), f"下载目录中没有附件：{root_file}")
                require(root_file.read_bytes() == expected_content, f"下载目录中的附件内容不匹配：{root_file}")
                output_line = (
                    f"下载文件：{saved_name}（{len(expected_content)} 字节），"
                    f"保存至 {root_file.resolve()}"
                )
                require(output_line in multiple.stdout, f"CLI 摘要没有列出实际文件：{output_line}", multiple)
                multiple_disk_files.append(
                    {
                        "filename": saved_name,
                        "bytes": archived_file.stat().st_size,
                        "output_path": str(root_file.resolve()),
                        "archive_path": str(archived_file.resolve()),
                        "content_matches_fixture": archived_file.read_bytes() == expected_content,
                    }
                )
                saved_names.add(saved_name)
            require(saved_names == set(expected_files), f"同名附件未分别保存：{saved_names!r}")
            require(server.fixture_state["cookie_seen"], "下载请求没有携带本地页面设置的 Cookie")
            require(server.fixture_state["authorization_seen"], "本地页面没有发送认证头测试请求")
            assert_no_sensitive_output(multiple, multi_output, multi_urls)

            empty_recipe = workspace / "none.yaml"
            write_recipe(
                empty_recipe,
                "download-none-smoke",
                [{"navigate": {"url": base_url + "/empty"}}],
            )
            no_download = run_recipe(empty_recipe, empty_output)
            require(no_download.returncode == 0, "无下载配方执行失败", no_download)
            empty_record, empty_record_path = read_run_record(empty_output)
            require(empty_record.get("status") == "success", "无下载运行状态不成功")
            require(empty_record.get("downloads") == [], "无下载运行记录了附件")
            require(empty_record.get("download_failures") == [], "无下载运行记录了失败项")
            require(empty_record.get("download_status") == "none", "无下载状态应为 none")
            require("下载状态：无下载" in no_download.stdout, "CLI 摘要没有报告无下载状态", no_download)
            require("下载文件：无" in no_download.stdout, "CLI 摘要没有报告无下载文件", no_download)
            assert_no_sensitive_output(no_download, empty_output, [])

            failure_recipe = workspace / "failure.yaml"
            write_recipe(
                failure_recipe,
                "download-failure-smoke",
                [
                    {"navigate": {"url": base_url + "/failure"}},
                    {"click": {"selector": "#broken", "expect_download": True}},
                ],
            )
            failed_download = run_recipe(failure_recipe, failure_output)
            require(failed_download.returncode == 0, "失败下载配方执行失败", failed_download)
            failure_record, _ = read_run_record(failure_output)
            require(failure_record.get("status") == "success", "下载失败不应令配方点击步骤失败")
            require(server.fixture_state["truncated_response_sent"], "失败场景未发送截断的附件响应")
            failures = failure_record.get("download_failures")
            require(isinstance(failures, list) and len(failures) == 1, f"应有一条下载失败记录：{failures!r}")
            failure = failures[0]
            require(failure.get("filename") == "report.csv", f"失败项文件名不正确：{failure!r}")
            require(failure.get("status") == "failed", f"失败项状态不正确：{failure!r}")
            require(failure.get("error") == "download failed", f"失败项包含意外错误信息：{failure!r}")
            require(not failure.get("path"), f"失败项不应包含成功保存路径：{failure!r}")
            require(failure_record.get("downloads") == [], "失败附件被错误记录为成功")
            require(failure_record.get("download_status") == "failed", "失败下载状态应为 failed")
            require("下载状态：失败" in failed_download.stdout, "CLI 摘要没有报告下载失败", failed_download)
            require("下载文件：无" in failed_download.stdout, "失败下载被 CLI 摘要列为成功文件", failed_download)
            require("下载失败数：1" in failed_download.stdout, "CLI 摘要没有报告失败数", failed_download)
            require(
                {path.name for path in failure_output.iterdir() if path.is_file()} == {"report.md"},
                f"失败附件留下了不完整文件：{list(failure_output.iterdir())!r}",
            )
            assert_no_sensitive_output(failed_download, failure_output, failure_urls)

            multiple_record_path = multi_output / "runs" / multiple_record["run_id"] / "run.json"
            failure_record_path = failure_output / "runs" / failure_record["run_id"] / "run.json"
            evidence = {
                "smoke": "scripts/smoke_download_results.py",
                "browser_environment": environment,
                "scenarios": {
                    "multiple_same_name_downloads": scenario_evidence(
                        multi_recipe,
                        multi_output,
                        multiple,
                        multiple_record,
                        multiple_record_path,
                        multiple_disk_files,
                    ),
                    "no_download": scenario_evidence(
                        empty_recipe,
                        empty_output,
                        no_download,
                        empty_record,
                        empty_record_path,
                        [],
                    ),
                    "failed_download_not_success": scenario_evidence(
                        failure_recipe,
                        failure_output,
                        failed_download,
                        failure_record,
                        failure_record_path,
                        [],
                    ),
                },
                "sensitive_information_redaction": "passed",
                "disk_content_verification": "passed",
                "smoke_exit_code": 0,
            }
            evidence_json = json.dumps(evidence, ensure_ascii=False, indent=2)
            forbidden_values = [COOKIE_VALUE, AUTHORIZATION_VALUE, URL_TOKEN]
            require(
                all(value not in evidence_json for value in forbidden_values),
                "证据摘要泄露了敏感测试值",
            )
            print("=== 浏览器下载结果烟测完整证据 ===")
            print(evidence_json)
            print("=== 浏览器下载结果烟测退出码：0 ===")
            return 0
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
