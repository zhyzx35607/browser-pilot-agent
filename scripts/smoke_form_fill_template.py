#!/usr/bin/env python3
"""Exercise the saved form-template CLI against a real local browser page."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock, Thread
from typing import Any
from urllib.parse import urlsplit
from urllib.request import urlopen

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from browser_pilot.form_templates.mapping import fill_fields, preview_fields

FIXTURE_ROOT = ROOT / "examples" / "form_template_smoke"
TEMPLATE_NAME = "中文表单"
UPDATED_NAME = "更新后的姓名"
INITIAL_VALUES = {
    "full_name": "原始姓名",
    "email": "keep@example.test",
    "notes": "保持不变",
    "updates": True,
}
TARGET_VALUES = {
    "full_name": "目标页姓名",
    "email": "target@example.test",
    "notes": "目标页备注保持不变",
    "updates": False,
}


class FixtureHandler(SimpleHTTPRequestHandler):
    """Serve the fixture and collect browser events and form snapshots."""

    events: list[dict[str, Any]] = []
    events_lock = Lock()

    def send_response(self, code: int, message: str | None = None) -> None:
        if code >= 500:
            with self.events_lock:
                self.events.append({"kind": "http-error", "status": code, "path": self.path})
        super().send_response(code, message)

    def _send_json(self, payload: Any, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if urlsplit(self.path).path == "/events.json":
            with self.events_lock:
                events = list(self.events)
            self._send_json({"events": events})
            return
        super().do_GET()

    def do_POST(self) -> None:
        path = urlsplit(self.path).path
        if path == "/submit":
            with self.events_lock:
                self.events.append({"kind": "submit-request"})
            self._send_json({"ok": True})
            return
        if path != "/events":
            self.send_error(404)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            event = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
            self.send_error(400)
            return
        if not isinstance(event, dict):
            self.send_error(400)
            return
        with self.events_lock:
            self.events.append(event)
        self._send_json({"ok": True})

    def log_message(self, format: str, *args: object) -> None:
        pass


def run_cli(profile: Path, environment: dict[str, str], *arguments: str) -> str:
    command = [
        sys.executable,
        "-m",
        "browser_pilot.cli",
        "form-template",
        *arguments,
        "--profile",
        str(profile),
    ]
    result = subprocess.run(
        command,
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    output = result.stdout + result.stderr
    if result.returncode != 0:
        raise AssertionError(
            f"CLI failed with exit code {result.returncode}: {' '.join(command)}\n{output}"
        )
    return output


def read_events(base_url: str) -> list[dict[str, Any]]:
    with urlopen(f"{base_url}/events.json", timeout=5) as response:
        payload = json.load(response)
    events = payload.get("events") if isinstance(payload, dict) else None
    if not isinstance(events, list):
        raise AssertionError(f"Unexpected event response: {payload!r}")
    return events


def wait_for_events(
    base_url: str, expected_count: int, timeout: float = 10.0
) -> list[dict[str, Any]]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        events = read_events(base_url)
        if len(events) >= expected_count:
            return events
        time.sleep(0.1)
    return read_events(base_url)


def verify_live_form(url: str, fields: list[dict[str, Any]]) -> None:
    errors: list[str] = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            page = browser.new_page()
            page.on("pageerror", lambda error: errors.append(f"pageerror: {error}"))
            page.on(
                "console",
                lambda message: errors.append(f"console.error: {message.text}")
                if message.type == "error" else None,
            )
            page.on(
                "response",
                lambda response: errors.append(f"HTTP {response.status}: {response.url}")
                if response.status >= 500 else None,
            )
            page.goto(url, wait_until="networkidle")
            preview = preview_fields(page, fields)
            assert [field["name"] for field in preview if field["status"] == "matched"] == ["full_name"]
            assert page.evaluate("snapshot()") == TARGET_VALUES
            filled = fill_fields(page, fields)
            assert [field["name"] for field in filled if field["status"] == "filled"] == ["full_name"]
            assert page.evaluate("snapshot()") == {**TARGET_VALUES, "full_name": UPDATED_NAME}
            page.wait_for_load_state("networkidle")
        finally:
            browser.close()
    assert not errors, errors


def main() -> int:
    environment = os.environ.copy()
    project_path = str(ROOT)
    existing_pythonpath = environment.get("PYTHONPATH")
    environment["PYTHONPATH"] = (
        project_path
        if not existing_pythonpath
        else os.pathsep.join([project_path, existing_pythonpath])
    )

    handler = partial(FixtureHandler, directory=str(FIXTURE_ROOT))
    with FixtureHandler.events_lock:
        FixtureHandler.events.clear()
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server_thread = Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    base_url = f"http://127.0.0.1:{server.server_port}"
    page_url = f"{base_url}/index.html"
    target_url = f"{page_url}?target=1"
    try:
        with tempfile.TemporaryDirectory(
            prefix="form-template-smoke-", dir=environment.get("TMPDIR")
        ) as temporary:
            work = Path(temporary)
            profile = work / "profile"
            preview_dir = work / "preview"
            fill_dir = work / "fill"

            create_start = len(read_events(base_url))
            create_output = run_cli(
                profile, environment, "create", TEMPLATE_NAME, page_url,
                "--set", f"姓名={UPDATED_NAME}",
            )
            assert "已创建填表模板" in create_output, create_output
            template_files = sorted((profile / "form-templates").glob("*.json"))
            assert len(template_files) == 1, template_files
            template = json.loads(template_files[0].read_text(encoding="utf-8"))
            assert template["name"] == TEMPLATE_NAME and template["url"] == page_url, template
            fields = {field["name"]: field for field in template["fields"]}
            assert set(fields) == set(INITIAL_VALUES), fields
            for name, value in {**INITIAL_VALUES, "full_name": UPDATED_NAME}.items():
                assert fields[name]["value"] == value, fields[name]
                assert bool(fields[name].get("skip")) == (name != "full_name"), fields[name]
            assert TEMPLATE_NAME in run_cli(profile, environment, "list")
            create_events = wait_for_events(base_url, create_start + 1)[create_start:]
            assert any(event.get("kind") == "ready" for event in create_events), create_events
            assert all(
                event.get("kind") not in {"input", "change"} for event in create_events
            ), create_events
            assert all(event.get("values") == INITIAL_VALUES for event in create_events), create_events

            preview_start = len(read_events(base_url))
            preview_output = run_cli(
                profile, environment, "preview", TEMPLATE_NAME,
                "--url", target_url, "--out", str(preview_dir),
            )
            assert "预览报告" in preview_output, preview_output
            preview_report = json.loads((preview_dir / "preview.json").read_text(encoding="utf-8"))
            assert preview_report["url"] == target_url, preview_report
            expected_statuses = {name: "skipped" for name in INITIAL_VALUES}
            expected_statuses["full_name"] = "matched"
            assert len(preview_report["fields"]) == len(fields), preview_report
            preview_statuses = {
                field["name"]: field["status"] for field in preview_report["fields"]
            }
            assert preview_statuses == expected_statuses, preview_report
            preview_events = wait_for_events(base_url, preview_start + 1)[preview_start:]
            assert any(
                event.get("kind") == "ready" and event.get("target")
                for event in preview_events
            ), preview_events
            assert all(
                event.get("kind") not in {"input", "change"} for event in preview_events
            ), preview_events
            assert all(event.get("values") == TARGET_VALUES for event in preview_events), preview_events

            fill_start = len(read_events(base_url))
            fill_output = run_cli(
                profile, environment, "fill", TEMPLATE_NAME,
                "--url", target_url, "--out", str(fill_dir),
            )
            assert "填入结果" in fill_output, fill_output
            fill_report = json.loads((fill_dir / "report.json").read_text(encoding="utf-8"))
            assert fill_report["url"] == target_url, fill_report
            assert len(fill_report["rows"]) == 1, fill_report
            row = fill_report["rows"][0]
            assert row["url"] == target_url and not row["failed"], row
            assert row["filled"] == {fields["full_name"]["label"]: UPDATED_NAME}, row
            assert set(row["skipped"]) == {
                fields[name]["label"] for name in fields if name != "full_name"
            }, row
            expected_statuses["full_name"] = "filled"
            assert len(row["fields"]) == len(fields), row
            filled_statuses = {field["name"]: field["status"] for field in row["fields"]}
            assert filled_statuses == expected_statuses, row
            assert json.loads((fill_dir / "row-001.json").read_text(encoding="utf-8")) == row
            assert Path(row["screenshot"]).read_bytes().startswith(b"\x89PNG\r\n\x1a\n")

            fill_events = wait_for_events(base_url, fill_start + 2)[fill_start:]
            inputs = [event for event in fill_events if event.get("kind") in {"input", "change"}]
            assert inputs and all(event.get("field") == "full_name" for event in inputs), fill_events
            expected_values = {**TARGET_VALUES, "full_name": UPDATED_NAME}
            snapshots = [event["values"] for event in fill_events if "values" in event]
            assert snapshots and snapshots[-1] == expected_values, fill_events
            for snapshot in snapshots:
                assert {**snapshot, "full_name": UPDATED_NAME} == expected_values, fill_events

            verify_live_form(target_url, template["fields"])
            errors = [event for event in read_events(base_url) if event.get("kind") in {
                "console.error", "pageerror", "http-error", "submit", "submit-request",
            }]
            assert not errors, errors
            print(
                "form-template create/list/preview/fill smoke passed; "
                "only 姓名 changed; no submission or browser errors"
            )
            print("Playwright：console.error=0，pageerror=0，HTTP5xx=0。")
            return 0
    finally:
        server.shutdown()
        server.server_close()
        server_thread.join(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
