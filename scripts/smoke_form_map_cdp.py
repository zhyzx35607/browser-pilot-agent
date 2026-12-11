#!/usr/bin/env python3
"""Verify the local form map and CLI exit using a real external CDP browser."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]


def stop_process(process: subprocess.Popen | None) -> None:
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def main() -> None:
    factory = ROOT / ".factory"
    factory.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="form-map-cdp-", dir=factory) as temp:
        work = Path(temp)
        profile = work / "browser-profile"
        output = work / "fields.json"
        active_port = profile / "DevToolsActivePort"
        command_process = browser_process = None

        with sync_playwright() as playwright, (work / "chromium.log").open("w") as log:
            try:
                browser_process = subprocess.Popen(
                    [
                        playwright.chromium.executable_path,
                        "--headless=new",
                        "--no-sandbox",
                        "--disable-dev-shm-usage",
                        "--no-first-run",
                        "--remote-debugging-port=0",
                        "--remote-debugging-address=127.0.0.1",
                        f"--user-data-dir={profile}",
                        "about:blank",
                    ],
                    stdout=log,
                    stderr=log,
                )
                deadline = time.monotonic() + 15
                while not active_port.exists():
                    assert browser_process.poll() is None, "Chromium 提前退出"
                    assert time.monotonic() < deadline, "Chromium 调试端口启动超时"
                    time.sleep(0.1)
                port = active_port.read_text().splitlines()[0]
                endpoint = f"http://127.0.0.1:{port}"
                inspector = playwright.chromium.connect_over_cdp(endpoint, timeout=10_000)
                page = inspector.contexts[0].pages[0]
                page.set_default_timeout(10_000)
                page.set_viewport_size({"width": 1100, "height": 700})
                page.goto((ROOT / "examples/form_map/form.html").as_uri())
                # Use synthetic input to check that the CLI exports metadata only.
                page.evaluate("""() => {
                  document.querySelector('#email').value = 'private@example.test';
                  document.querySelector('#notes').value = 'private-note-sentinel';
                }""")
                command_process = subprocess.Popen(
                    [
                        sys.executable, "-m", "browser_pilot.cli", "form-map",
                        "--cdp-url", endpoint, "--interactive", "--out", str(output),
                    ],
                    cwd=ROOT,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                )
                panel = page.locator("[data-browser-pilot-form-map]")
                deadline = time.monotonic() + 30
                while panel.count() == 0 and command_process.poll() is None:
                    if time.monotonic() >= deadline:
                        stop_process(command_process)
                        stdout, stderr = command_process.communicate(timeout=5)
                        raise AssertionError(f"字段地图未挂载到当前标签页\n{stdout}\n{stderr}")
                    time.sleep(0.1)
                if command_process.poll() is not None:
                    stdout, stderr = command_process.communicate(timeout=5)
                    raise AssertionError(f"form-map 提前退出\n{stdout}\n{stderr}")

                assert page.evaluate("window.scrollY") == 0
                panel.get_by_role("button", name="补充说明", exact=False).click()
                expect(page.locator("#notes")).to_have_attribute(
                    "data-browser-pilot-form-map-highlight", "true"
                )
                assert page.evaluate("window.scrollY") > 0
                expect(panel.locator('[role="status"]')).to_have_text(
                    "已定位并高亮「补充说明」"
                )
                page.close()
                stdout, stderr = command_process.communicate(timeout=15)
                assert command_process.returncode == 0, stdout + stderr
                assert browser_process.poll() is None, "CLI 退出时关闭了外部 Chromium"
                check_page = inspector.contexts[0].new_page()
                check_page.set_content("<title>会话仍可使用</title>")
                assert check_page.title() == "会话仍可使用"

                serialized = output.read_text(encoding="utf-8")
                fields = json.loads(serialized)["fields"]
                assert len(fields) == 10
                assert all("value" not in field for field in fields)
                assert "private@example.test" not in serialized
                assert "private-note-sentinel" not in serialized
                print("CDP 扫描 10 个字段、点击滚动高亮、关闭页面退出及外部 Chromium 会话保留均通过")
                print("脱敏检查通过：JSON 未导出输入值，临时浏览器配置随烟测清理")
                print(stdout, end="")
            finally:
                # Stop the browser even if CLI cleanup fails; Playwright disconnects
                # after our owned processes have exited.
                try:
                    stop_process(command_process)
                finally:
                    stop_process(browser_process)


if __name__ == "__main__":
    main()
