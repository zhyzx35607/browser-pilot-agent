"""Exercise page attachment preview and selected downloads through the CLI."""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import quote

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CHINESE_CONTENT = "附件内容：季度计划\n".encode("utf-8")
MANIFEST_NAMED_CONTENT = b"This attachment is named like the generated manifest.\n"
EXISTING_CONTENT = b"Keep the original destination untouched.\n"


class AttachmentHandler(BaseHTTPRequestHandler):
    request_paths: list[str] = []

    def do_GET(self) -> None:
        self.request_paths.append(self.path)
        if self.path == "/":
            page = """<!doctype html>
<html><body>
  <a href="/attachments/chinese.txt">Quarterly report (中文)</a>
  <a href="/attachments/download-manifest.json">Manifest-named attachment</a>
  <a href="/attachments/missing.txt">Missing report</a>
</body></html>"""
            self._send(200, "text/html; charset=utf-8", page.encode("utf-8"))
        elif self.path == "/attachments/chinese.txt":
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header(
                "Content-Disposition",
                "attachment; filename*=UTF-8''" + quote("报告.txt"),
            )
            self.send_header("Content-Length", str(len(CHINESE_CONTENT)))
            self.end_headers()
            self.wfile.write(CHINESE_CONTENT)
        elif self.path == "/attachments/download-manifest.json":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header(
                "Content-Disposition",
                'attachment; filename="download-manifest.json"',
            )
            self.send_header("Content-Length", str(len(MANIFEST_NAMED_CONTENT)))
            self.end_headers()
            self.wfile.write(MANIFEST_NAMED_CONTENT)
        elif self.path == "/attachments/missing.txt":
            self._send(404, "text/plain; charset=utf-8", b"Attachment not found\n")
        else:
            self._send(404, "text/plain; charset=utf-8", b"Not found\n")

    def log_message(self, format: str, *args: object) -> None:
        return

    def _send(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def run_cli(work: Path, phase: str, *arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment.update(TMPDIR=str(work), PYTHONDONTWRITEBYTECODE="1")
    executable = shutil.which("browser-pilot")
    command = (
        [executable, "download-links", *arguments]
        if executable
        else [sys.executable, "-m", "browser_pilot.cli", "download-links", *arguments]
    )
    print(f"$ {shlex.join(command)}")
    result = subprocess.run(
        command,
        cwd=PROJECT_ROOT,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=environment,
        timeout=120,
    )
    (work / f"{phase}.json").write_text(
        json.dumps(
            {
                "command": result.args,
                "returncode": result.returncode,
                "stdout": result.stdout,
                "stderr": result.stderr,
            },
            ensure_ascii=False,
            indent=2,
        ) + "\n",
        encoding="utf-8",
    )
    print(f"退出码：{result.returncode}")
    if result.stdout:
        print(result.stdout, end="" if result.stdout.endswith("\n") else "\n")
    if result.stderr:
        print(result.stderr, end="" if result.stderr.endswith("\n") else "\n")
    return result


def require(
    condition: bool,
    message: str,
    result: subprocess.CompletedProcess[str] | None = None,
) -> None:
    if condition:
        return
    if result is not None:
        message += (
            f"\n退出码：{result.returncode}\n"
            f"标准输出：\n{result.stdout}\n标准错误：\n{result.stderr}"
        )
    raise AssertionError(message)


def read_manifest(
    result: subprocess.CompletedProcess[str],
    path: Path,
    page_url: str,
    expected_urls: set[str],
) -> dict[str, dict[str, str]]:
    reported = [line for line in result.stdout.splitlines() if line.startswith("结果清单：")]
    require(reported == [f"结果清单：{path}"], "CLI 报告的清单路径不正确", result)
    manifest = json.loads(path.read_text(encoding="utf-8"))
    require(
        isinstance(manifest, dict)
        and set(manifest) == {"results"}
        and isinstance(manifest["results"], list),
        "JSON 清单顶层结构不正确",
    )
    rows = manifest["results"]
    fields = {"source_page", "attachment_url", "path", "status", "error"}
    require(
        len(rows) == len(expected_urls)
        and all(isinstance(row, dict) and set(row) == fields for row in rows),
        "清单条目数或来源、附件、路径、状态、错误字段不正确",
    )
    rows_by_url = {row["attachment_url"]: row for row in rows}
    require(set(rows_by_url) == expected_urls, "清单包含未选附件或遗漏已选附件")
    require(all(row["source_page"] == page_url for row in rows), "清单来源网页不正确")
    return rows_by_url


def require_saved(row: dict[str, str], path: Path, content: bytes) -> None:
    require(
        row["status"] == "success"
        and Path(row["path"]) == path
        and not row["error"],
        f"成功清单的状态、保存路径或错误字段不正确：{path.name}",
    )
    require(path.read_bytes() == content, f"附件内容逐字节校验失败：{path.name}")


def main() -> int:
    work = Path(tempfile.mkdtemp(
        prefix="browser-pilot-page-attachment-",
        dir=os.environ.get("TMPDIR") or tempfile.gettempdir(),
    )).resolve()
    print(f"证据目录：{work}", flush=True)
    AttachmentHandler.request_paths = []
    server = HTTPServer(("127.0.0.1", 0), AttachmentHandler)
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    try:
        base_url = f"http://127.0.0.1:{server.server_address[1]}"
        page_url = f"{base_url}/"
        chinese_url = f"{base_url}/attachments/chinese.txt"
        manifest_named_url = f"{base_url}/attachments/download-manifest.json"
        missing_url = f"{base_url}/attachments/missing.txt"

        profile = work / "profile"
        preview_out = work / "preview-output"
        download_out = work / "download-output"
        common = [page_url, "--profile", str(profile)]
        preview = run_cli(work, "01-preview", *common, "--out", str(preview_out), "--preview")
        require(preview.returncode == 0, "附件预览失败", preview)
        numbered_lines = [
            line.strip() for line in preview.stdout.splitlines() if re.match(r"\s*\d+\.", line)
        ]
        require(
            numbered_lines == [
                f"1. Quarterly report (中文) — {chinese_url}",
                f"2. Manifest-named attachment — {manifest_named_url}",
                f"3. Missing report — {missing_url}",
            ],
            "预览编号、标签、目标网址或顺序不正确",
            preview,
        )
        require(
            "仅预览；未下载任何文件，也未创建下载目录。" in preview.stdout,
            "预览未明确提示不下载文件且不创建下载目录",
            preview,
        )
        require(not preview_out.exists(), "预览创建了下载目录")
        require(
            not any(path.startswith("/attachments/") for path in AttachmentHandler.request_paths),
            "预览请求了附件而不是仅列出链接",
        )

        download_out.mkdir()
        original_path = download_out / "报告.txt"
        original_path.write_bytes(EXISTING_CONTENT)
        selected = run_cli(
            work, "02-selected", *common, "--out", str(download_out), "--select", "1,2",
        )
        require(
            selected.returncode == 0
            and "下载完成：成功 2 个，失败 0 个。" in selected.stdout,
            "按编号选择前两个附件未全部成功",
            selected,
        )
        chinese_path = download_out / "报告_2.txt"
        manifest_named_attachment = download_out / "download-manifest.json"
        selected_manifest_path = download_out / "download-manifest_2.json"
        rows = read_manifest(
            selected, selected_manifest_path, page_url, {chinese_url, manifest_named_url},
        )
        require_saved(rows[chinese_url], chinese_path, CHINESE_CONTENT)
        require_saved(rows[manifest_named_url], manifest_named_attachment, MANIFEST_NAMED_CONTENT)
        require(original_path.read_bytes() == EXISTING_CONTENT, "既有中文同名文件被覆盖")
        expected_names = {"报告.txt", "报告_2.txt", "download-manifest.json", "download-manifest_2.json"}
        require(
            {path.name for path in download_out.iterdir()} == expected_names,
            "首次下载目录含有未预期文件或缺少附件与清单",
        )
        selected_requests = [
            path for path in AttachmentHandler.request_paths if path.startswith("/attachments/")
        ]
        require(
            selected_requests == ["/attachments/chinese.txt", "/attachments/download-manifest.json"],
            f"首次下载未严格限定为前两个附件：{selected_requests!r}",
        )

        preserved = {path: path.read_bytes() for path in download_out.iterdir()}
        request_count = len(AttachmentHandler.request_paths)
        mixed = run_cli(
            work, "03-mixed", *common, "--out", str(download_out), "--select", "1,3",
        )
        mixed_output = mixed.stdout + mixed.stderr
        require(mixed.returncode == 1, "混合成功与失败未返回退出码 1", mixed)
        require(
            "部分下载失败：成功 1 个，失败 1 个。" in mixed_output
            and "下载失败：Missing report" in mixed_output
            and "HTTP 状态码 404" in mixed_output,
            "同次混合下载未明确报告一个成功和真实 HTTP 404 失败",
            mixed,
        )
        mixed_requests = [
            path for path in AttachmentHandler.request_paths[request_count:]
            if path.startswith("/attachments/")
        ]
        require(
            mixed_requests == ["/attachments/chinese.txt", "/attachments/missing.txt"],
            f"混合下载未严格限定为编号 1、3：{mixed_requests!r}",
        )
        mixed_manifest_path = download_out / "download-manifest_3.json"
        rows = read_manifest(mixed, mixed_manifest_path, page_url, {chinese_url, missing_url})
        require_saved(rows[chinese_url], download_out / "报告_3.txt", CHINESE_CONTENT)
        failed_row = rows[missing_url]
        require(
            failed_row["status"] == "failure" and not failed_row["path"]
            and "404" in failed_row["error"],
            "混合清单未记录真实 404 失败、空保存路径和错误原因",
        )
        require(not (download_out / "missing.txt").exists(), "404 响应被保存为附件")
        require(
            all(path.read_bytes() == content for path, content in preserved.items()),
            "混合下载改写了既有文件、先前成功附件或先前 JSON 清单",
        )
        require(
            {path.name for path in download_out.iterdir()}
            == expected_names | {"报告_3.txt", "download-manifest_3.json"},
            "混合下载目录含有未预期文件或缺少成功附件与清单",
        )
        print("网页附件下载实跑通过：精确预览、中文防覆盖、同次成功与 404 失败、两份完整清单。")
        print(f"命令、退出码、输出、附件和清单已保留：{work}")
        return 0
    finally:
        server.shutdown()
        server.server_close()
        server_thread.join(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
