"""Exercise linked downloads through the installed CLI and real Chromium."""

from __future__ import annotations

import collections
import os
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from examples.linked_downloads.server import (
    SESSION_COOKIE,
    SESSION_VALUE,
    make_server,
)


def served_bytes(url: str, path: str, cookie: str | None = None) -> bytes:
    headers = {"Cookie": cookie} if cookie else {}
    request = urllib.request.Request(url + path, headers=headers)
    with urllib.request.urlopen(request, timeout=10) as response:
        return response.read()


def run_cli(*arguments: str, input_text: str | None = None) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    temp_root = Path(environment.get("TMPDIR", tempfile.gettempdir()))
    environment["UV_PROJECT_ENVIRONMENT"] = str(temp_root / "venv")
    return subprocess.run(
        ["uv", "run", "browser-pilot", "download-links", *arguments],
        cwd=PROJECT_ROOT,
        check=False,
        input=input_text,
        capture_output=True,
        text=True,
        env=environment,
        timeout=120,
    )


def require_success(result: subprocess.CompletedProcess[str], phase: str) -> None:
    if result.returncode:
        raise RuntimeError(
            f"{phase} failed with exit code {result.returncode}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )


def result_manifest_path(output: str) -> Path:
    prefix = "结果清单："
    paths = [line[len(prefix) :].strip() for line in output.splitlines() if line.startswith(prefix)]
    if len(paths) != 1 or not paths[0]:
        raise AssertionError(f"CLI did not report exactly one result manifest path:\n{output}")
    return Path(paths[0])


def main() -> int:
    server = make_server("127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}"
        with tempfile.TemporaryDirectory(prefix="browser-pilot-linked-downloads-") as root:
            work = Path(root)
            profile = work / "session-state"
            profile.mkdir()
            preview_out = work / "preview"
            empty_out = work / "empty-selection"
            downloads = work / "downloads"

            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                context = browser.new_context()
                try:
                    page = context.new_page()
                    page.goto(url, wait_until="domcontentloaded")
                    page.get_by_label("Username").fill("demo")
                    page.get_by_label("Password").fill("download")
                    page.get_by_role("button", name="Sign in").click()
                    page.wait_for_url(url + "/")
                    cookies = context.cookies(url)
                    session = next(
                        (
                            cookie["value"]
                            for cookie in cookies
                            if cookie["name"] == SESSION_COOKIE
                        ),
                        None,
                    )
                    if session != SESSION_VALUE:
                        raise AssertionError(
                            "The example login did not establish its session cookie"
                        )
                    context.storage_state(path=str(profile / "storage-state.json"))
                finally:
                    context.close()
                    browser.close()

            try:
                served_bytes(url, "/attachments/quarterly-report")
            except urllib.error.HTTPError as exc:
                if exc.code != 401:
                    raise
            else:
                raise AssertionError("Protected attachment was available without a session")

            expected = collections.Counter(
                [
                    served_bytes(url, "/files/operations-report.pdf"),
                    served_bytes(
                        url,
                        "/attachments/quarterly-report",
                        f"{SESSION_COOKIE}={session}",
                    ),
                    served_bytes(url, "/region-a/report.csv"),
                    served_bytes(url, "/region-b/report.csv"),
                ]
            )

            preview = run_cli(
                url,
                "--profile",
                str(profile),
                "--out",
                str(preview_out),
                "--type",
                "pdf",
                "--preview",
            )
            require_success(preview, "PDF preview")
            preview_text = preview.stdout
            for label in (
                "Operations report PDF",
                "Session-protected quarterly report PDF",
                "Broken report PDF",
            ):
                if label not in preview_text:
                    raise AssertionError(f"PDF preview omitted {label!r}:\n{preview_text}")
            if "Operations summary CSV" in preview_text:
                raise AssertionError("The PDF type filter included a CSV link")
            if preview_out.exists() and any(preview_out.iterdir()):
                raise AssertionError("Preview-only mode wrote files")

            empty = run_cli(
                url,
                "--profile",
                str(profile),
                "--out",
                str(empty_out),
                input_text="\n",
            )
            require_success(empty, "empty selection")
            if empty_out.exists() and any(empty_out.iterdir()):
                raise AssertionError("An empty selection wrote files")
            if "未选择文件；未下载任何内容。" not in (empty.stdout + empty.stderr):
                raise AssertionError(
                    f"Empty selection was not reported clearly:\n{empty.stdout}{empty.stderr}"
                )

            selected = run_cli(
                url,
                "--profile",
                str(profile),
                "--out",
                str(downloads),
                "--select",
                "1,3,4,5,6",
            )
            if selected.returncode != 1:
                raise RuntimeError(
                    "Partial download failure did not return exit code 1\n"
                    f"stdout:\n{selected.stdout}\nstderr:\n{selected.stderr}"
                )
            output = selected.stdout + selected.stderr
            manifest_path = result_manifest_path(output)
            if not manifest_path.is_file():
                raise AssertionError(f"Reported result manifest does not exist: {manifest_path}")
            saved_files = [
                path
                for path in downloads.rglob("*")
                if path.is_file() and path.resolve() != manifest_path.resolve()
            ]
            actual = collections.Counter(path.read_bytes() for path in saved_files)
            if actual != expected:
                raise AssertionError(
                    "Downloaded bytes do not match the served files, or duplicate names "
                    "collided.\n"
                    f"expected {expected!r}\nactual {actual!r}\n"
                    f"stdout:\n{selected.stdout}\nstderr:\n{selected.stderr}"
                )
            if (
                "部分下载失败：成功 4 个，失败 1 个。" not in output
                or "下载失败：Broken report PDF" not in output
                or "missing.pdf" not in output
                or "404" not in output
            ):
                raise AssertionError(f"Final summary omitted the partial failure or 404:\n{output}")
            for saved in saved_files:
                if saved.name not in output or str(saved.stat().st_size) not in output:
                    raise AssertionError(
                        f"Final summary omitted filename or size for {saved.name!r}:\n{output}"
                    )

            print(
                "Linked downloads smoke passed: authenticated attachment, preview filter, "
                "empty selection, distinct duplicate names, byte matches, and partial failure."
            )
            return 0
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
