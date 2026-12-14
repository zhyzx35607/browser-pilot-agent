#!/usr/bin/env python3
"""Run a local Browser Pilot recording and replay smoke test."""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

ROOT = Path(__file__).resolve().parents[1]


class FormServer(ThreadingHTTPServer):
    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), FormHandler)
        self.submissions: list[dict[str, str]] = []


class FormHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == "/":
            self._html(
                """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<title>录制测试</title><a id="open-form" href="/form">开始填写</a></html>"""
            )
        elif path == "/form":
            self._html(
                """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<title>测试表单</title><form action="/done" method="post">
<style>label,input,select,button{display:block;margin:8px}input{width:220px}</style>
<label for="full-name">姓名</label><input id="full-name" name="full_name">
<label for="plan">方案</label><select id="plan" name="plan">
<option value="">请选择</option><option value="starter">入门版</option>
<option value="team">团队版</option></select>
<button id="submit-form" type="submit">提交申请</button></form></html>"""
            )
        elif path == "/submissions.json":
            body = json.dumps(self.server.submissions, ensure_ascii=False).encode()
            self._send(body, "application/json; charset=utf-8")
        else:
            self.send_error(404)

    def do_POST(self) -> None:
        if self.path != "/done":
            self.send_error(404)
            return
        size = int(self.headers.get("Content-Length", "0"))
        values = parse_qs(self.rfile.read(size).decode("utf-8"), keep_blank_values=True)
        row = {key: value[-1] for key, value in values.items()}
        self.server.submissions.append(row)
        name = row.get("full_name", "")
        plan = row.get("plan", "")
        self._html(
            "<!doctype html><html lang='zh-CN'><meta charset='utf-8'>"
            f"<h1 id='receipt'>提交成功：{name}（{plan}）</h1></html>"
        )

    def _html(self, page: str) -> None:
        self._send(page.encode("utf-8"), "text/html; charset=utf-8")

    def _send(self, body: bytes, content_type: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


def run_cli(*args: str) -> str:
    result = subprocess.run(
        ["browser-pilot", *args],
        cwd=ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(f"命令执行失败（{result.returncode}）：\n{result.stdout}")
    return result.stdout


def xdotool(*args: str) -> str:
    result = subprocess.run(
        ["xdotool", *args],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(f"xdotool 执行失败：{' '.join(args)}\n{result.stdout}")
    return result.stdout.strip()


def wait_for_window(process: subprocess.Popen[str], title: str) -> str:
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if process.poll() is not None:
            output, _ = process.communicate()
            raise RuntimeError(f"录制命令提前退出：\n{output}")
        result = subprocess.run(
            ["xdotool", "search", "--onlyvisible", "--name", title],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.splitlines()[-1]
        time.sleep(0.1)
    raise RuntimeError(f"等待 Chromium 窗口超时：{title}")


def stop_recording(process: subprocess.Popen[str]) -> str:
    if process.poll() is None:
        process.send_signal(signal.SIGINT)
    try:
        output, _ = process.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        process.terminate()
        output, _ = process.communicate(timeout=5)
        raise RuntimeError(f"录制命令未能正常结束：\n{output}")
    if process.returncode:
        raise RuntimeError(f"录制命令失败（{process.returncode}）：\n{output}")
    return output


def main() -> int:
    if not os.environ.get("DISPLAY"):
        raise RuntimeError("录制烟测需要可见显示器；请使用 xvfb-run 启动")
    if not shutil.which("xdotool"):
        raise RuntimeError("录制烟测需要 xdotool 执行真实键盘输入")

    server = FormServer()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_port}"
    try:
        with tempfile.TemporaryDirectory(prefix="browser-pilot-action-recorder-") as temp:
            workspace = Path(temp)
            profile = workspace / "profile"
            recipe_name = "smoke-form"
            recorder_process = subprocess.Popen(
                [
                    "browser-pilot",
                    "recipe",
                    "record",
                    recipe_name,
                    base_url + "/",
                    "--profile",
                    str(profile),
                    "--stop-after",
                    "40",
                ],
                cwd=ROOT,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
            try:
                window_id = wait_for_window(recorder_process, "录制测试")
                xdotool("windowfocus", "--sync", window_id)

                xdotool("key", "--clearmodifiers", "ctrl+l")
                xdotool("key", "--clearmodifiers", "F6")
                xdotool("key", "--clearmodifiers", "Tab")
                xdotool("key", "--clearmodifiers", "Return")
                form_deadline = time.monotonic() + 10
                while time.monotonic() < form_deadline:
                    title = xdotool("getwindowname", window_id)
                    if "测试表单" in title:
                        break
                    time.sleep(0.1)
                else:
                    raise RuntimeError(
                        f"浏览器未通过键盘激活链接导航到表单，当前标题：{title}"
                    )

                xdotool("key", "--clearmodifiers", "Tab")
                xdotool("type", "--clearmodifiers", "--delay", "15", "Smoke Applicant")
                xdotool("key", "--clearmodifiers", "Tab")
                xdotool("key", "--clearmodifiers", "Home")
                xdotool("key", "--clearmodifiers", "Down")
                xdotool("key", "--clearmodifiers", "Down")
                xdotool("key", "--clearmodifiers", "Return")
                xdotool(
                    "keydown", "ctrl", "keydown", "alt", "keydown", "shift",
                    "key", "s", "keyup", "s", "keyup", "shift",
                    "keyup", "alt", "keyup", "ctrl",
                )
                time.sleep(0.2)
                xdotool("key", "--clearmodifiers", "Tab")
                xdotool("key", "--clearmodifiers", "Return")

                submission_deadline = time.monotonic() + 10
                while time.monotonic() < submission_deadline and not server.submissions:
                    time.sleep(0.05)
                if not server.submissions:
                    raise RuntimeError("真实浏览器操作未提交本地表单")
            finally:
                record_output = stop_recording(recorder_process)

            recipe_path = profile / "recipes" / f"{recipe_name}.json"
            recipe = json.loads(recipe_path.read_text(encoding="utf-8"))
            actions = [next(iter(step)) for step in recipe["steps"]]
            required = {"navigate", "click", "fill", "select", "screenshot"}
            missing = required.difference(actions)
            if missing:
                raise RuntimeError(
                    f"录制缺少动作 {sorted(missing)}，实际动作：{actions}\n{record_output}"
                )

            screenshot_steps = [
                step["screenshot"] for step in recipe["steps"] if "screenshot" in step
            ]
            if len(screenshot_steps) != 1:
                raise RuntimeError(f"录制的截图步骤不符：{screenshot_steps}")
            screenshot_name = screenshot_steps[0].get("name")
            if not isinstance(screenshot_name, str) or not screenshot_name:
                raise RuntimeError(f"录制的截图步骤缺少文件名：{screenshot_steps[0]}")

            recorded_value = "Smoke Applicant"
            edited_value = "Edited Applicant"
            fill_steps = [
                step["fill"]
                for step in recipe["steps"]
                if "fill" in step and "full-name" in str(step["fill"].get("selector", ""))
            ]
            if len(fill_steps) != 1 or fill_steps[0].get("value") != recorded_value:
                raise RuntimeError(f"录制的姓名输入步骤不符：{fill_steps}")
            recipe["steps"] = [
                ({"fill": {**step["fill"], "value": edited_value}}
                 if "fill" in step and "full-name" in str(step["fill"].get("selector", ""))
                 else step)
                for step in recipe["steps"]
            ]
            recipe_path.write_text(
                json.dumps(recipe, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            recipe_path.chmod(0o600)

            results_dir = workspace / "results"
            replay_output = run_cli(
                "recipe", "run", recipe_name,
                "--profile", str(profile), "--out", str(results_dir),
            )
            saved_recipe = json.loads(recipe_path.read_text(encoding="utf-8"))
            saved_actions = [next(iter(step)) for step in saved_recipe["steps"]]
            if not required.issubset(saved_actions):
                raise RuntimeError(f"保存的配方步骤清单不完整：{saved_actions}")

            if len(server.submissions) != 2:
                raise RuntimeError(f"录制和重放未各自提交表单：{server.submissions}")
            recorded, replayed = server.submissions
            if recorded.get("full_name") != recorded_value or recorded.get("plan") != "team":
                raise RuntimeError(f"录制提交结果不符：{recorded}")
            if replayed.get("full_name") != edited_value or replayed.get("plan") != "team":
                raise RuntimeError(f"编辑后的重放结果不符：{replayed}")

            recorded_screenshot = profile / "recipes" / screenshot_name
            replayed_screenshot = results_dir / screenshot_name
            for screenshot_path in (recorded_screenshot, replayed_screenshot):
                if not screenshot_path.is_file():
                    raise RuntimeError(f"截图产物不存在：{screenshot_path}")
                if not screenshot_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"):
                    raise RuntimeError(f"截图产物不是 PNG 文件：{screenshot_path}")

            print("真实 CLI 录制与重放通过。")
            print(f"捕获步骤：{len(saved_actions)}（{', '.join(saved_actions)}）")
            print(f"已验证录制值 {recorded_value} 和编辑后重放值 {edited_value}，方案均为 team。")
            print(f"已验证录制与重放截图：{recorded_screenshot.name}。")
            print(replay_output.strip())
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
