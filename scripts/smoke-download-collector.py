"""Exercise downloads through the installed CLI and a real persistent Chromium session."""

from __future__ import annotations

import collections
import csv
import os
import re
import stat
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

from browser_pilot.browser_session import open_browser_session, save_browser_session  # noqa: E402
from examples.download_collector.server import (  # noqa: E402
    SESSION_COOKIE,
    SESSION_VALUE,
    make_server,
)


def served_bytes(url: str, path: str, cookie: str | None = None) -> bytes:
    headers = {"Cookie": cookie} if cookie else {}
    request = urllib.request.Request(url + path, headers=headers)
    with urllib.request.urlopen(request, timeout=10) as response:
        return response.read()


def run_cli(*arguments: str) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    temp_root = Path(environment.get("TMPDIR", tempfile.gettempdir()))
    environment["UV_PROJECT_ENVIRONMENT"] = str(temp_root / "venv")
    return subprocess.run(
        ["uv", "run", "browser-pilot", "downloads", *arguments],
        cwd=PROJECT_ROOT,
        check=False,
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


def read_manifest(output_dir: Path) -> list[dict[str, str]]:
    manifest = output_dir / "manifest.csv"
    if not manifest.is_file():
        raise AssertionError(f"Download manifest was not written: {manifest}")
    with manifest.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def main() -> int:
    server = make_server("127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}"
        with tempfile.TemporaryDirectory(prefix="browser-pilot-download-collector-") as root:
            work = Path(root)
            profile = work / "chromium-profile"
            profile.mkdir()
            preview_out = work / "preview"
            selected_out = work / "selected"
            pattern_out = work / "pattern"

            # Establish the cookie in the same persistent profile the CLI will open.
            with sync_playwright() as playwright:
                context = open_browser_session(playwright, profile=profile)
                try:
                    page = context.pages[0] if context.pages else context.new_page()
                    page.goto(url, wait_until="domcontentloaded")
                    page.get_by_label("Username").fill("demo")
                    page.get_by_label("Password").fill("download")
                    page.get_by_role("button", name="Sign in").click()
                    page.wait_for_url(url + "/")
                    session = next(
                        (
                            cookie["value"]
                            for cookie in context.cookies(url)
                            if cookie["name"] == SESSION_COOKIE
                        ),
                        None,
                    )
                    if session != SESSION_VALUE:
                        raise AssertionError("Portal login did not establish its session cookie")
                finally:
                    try:
                        state_file = save_browser_session(context, profile=profile)
                        if stat.S_IMODE(state_file.stat().st_mode) != 0o600:
                            raise AssertionError("Saved browser session is not owner-only")
                    finally:
                        context.close()

            try:
                served_bytes(url, "/attachments/quarterly-report")
            except urllib.error.HTTPError as exc:
                if exc.code != 401:
                    raise
            else:
                raise AssertionError("Protected attachment was available without a session")

            expected = collections.Counter(
                [
                    served_bytes(url, "/files/direct-report.pdf"),
                    served_bytes(
                        url,
                        "/attachments/quarterly-report",
                        f"{SESSION_COOKIE}={session}",
                    ),
                    served_bytes(url, "/region-a/report"),
                    served_bytes(url, "/region-b/report"),
                    b"item,quantity\nWidget,4\nGadget,2\n",
                ]
            )

            preview = run_cli(
                url,
                "--profile",
                str(profile),
                "--out",
                str(preview_out),
                "--preview",
            )
            require_success(preview, "preview")
            labels = (
                "Direct operations report PDF",
                "Session protected quarterly report PDF",
                "North region report CSV",
                "South region report CSV",
                "Download generated summary CSV",
                "Broken report PDF",
            )
            for label in labels:
                if label not in preview.stdout:
                    raise AssertionError(f"Preview omitted {label!r}:\n{preview.stdout}")
            if (preview_out / "manifest.csv").exists() or (
                preview_out.exists() and any(preview_out.iterdir())
            ):
                raise AssertionError("Preview-only mode wrote download artifacts")

            numbers = re.findall(r"^\s*(\d+)\.\s+", preview.stdout, flags=re.MULTILINE)
            if len(numbers) != len(labels):
                raise AssertionError(
                    f"Expected {len(labels)} numbered candidates in preview, found {numbers!r}\n"
                    f"{preview.stdout}"
                )
            selected = run_cli(
                url,
                "--profile",
                str(profile),
                "--out",
                str(selected_out),
                "--select",
                ",".join(numbers),
            )
            if selected.returncode not in (0, 1):
                raise RuntimeError(
                    "Selected downloads failed unexpectedly\n"
                    f"stdout:\n{selected.stdout}\nstderr:\n{selected.stderr}"
                )
            output = selected.stdout + selected.stderr
            saved_files = [
                path
                for path in selected_out.rglob("*")
                if path.is_file() and path.name != "manifest.csv"
            ]
            actual = collections.Counter(path.read_bytes() for path in saved_files)
            if actual != expected:
                raise AssertionError(
                    "Saved bytes differ from the portal originals or same-name files collided.\n"
                    f"expected {expected!r}\nactual {actual!r}\n"
                    f"stdout:\n{selected.stdout}\nstderr:\n{selected.stderr}"
                )
            names = {path.name for path in saved_files}
            if "report.csv" not in names or "report_2.csv" not in names:
                raise AssertionError(f"Same-name files were not kept distinct: {names!r}")
            rows = read_manifest(selected_out)
            if len(rows) != len(labels):
                raise AssertionError(f"Expected one manifest row per attempted file, got {rows!r}")
            succeeded = [row for row in rows if not row["error"]]
            failed = [row for row in rows if row["error"]]
            if len(succeeded) != len(expected) or len(failed) != 1:
                raise AssertionError(f"Manifest did not record five successes and one failure: {rows!r}")
            if any(row["status"] != "completed" for row in succeeded) or any(
                row["status"] != "failed" for row in failed
            ):
                raise AssertionError(f"Manifest status values were incorrect: {rows!r}")
            for row in succeeded:
                path = Path(row["saved_path"])
                if not path.is_file() or row["source_page"] != url + "/":
                    raise AssertionError(f"Manifest omitted saved path or source page: {row!r}")
                if int(row["bytes"]) != path.stat().st_size:
                    raise AssertionError(f"Manifest byte count did not match {path}: {row!r}")
                if row["filename"] != path.name:
                    raise AssertionError(f"Manifest filename did not match {path}: {row!r}")
            if not any("missing.pdf" in row["source_url"] for row in failed):
                raise AssertionError(f"Manifest failure row was not the missing attachment: {failed!r}")
            for saved in saved_files:
                if saved.name not in output:
                    raise AssertionError(f"CLI summary omitted saved filename {saved.name!r}:\n{output}")

            # Exercise the filename-pattern path against the same logged-in profile.
            pattern = run_cli(
                url,
                "--profile",
                str(profile),
                "--out",
                str(pattern_out),
                "--pattern",
                "quarterly-report.pdf",
            )
            require_success(pattern, "filename-pattern download")
            pattern_files = [
                path for path in pattern_out.iterdir() if path.is_file() and path.name != "manifest.csv"
            ]
            if len(pattern_files) != 1 or pattern_files[0].read_bytes() != served_bytes(
                url,
                "/attachments/quarterly-report",
                f"{SESSION_COOKIE}={session}",
            ):
                raise AssertionError(
                    f"Filename pattern did not save the protected report: {pattern_files!r}\n"
                    f"stdout:\n{pattern.stdout}\nstderr:\n{pattern.stderr}"
                )
            pattern_rows = read_manifest(pattern_out)
            if len(pattern_rows) != 1 or pattern_rows[0]["error"]:
                raise AssertionError(f"Pattern manifest did not record one success: {pattern_rows!r}")

            print(
                "Download collector smoke passed: persistent login, link preview, explicit "
                "selection, filename pattern, browser download event, manifest, unique names, "
                "and byte-for-byte matches."
            )
            return 0
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
