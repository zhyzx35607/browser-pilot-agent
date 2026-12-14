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
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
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


class WindowUnavailable(RuntimeError):
    """The browser window disappeared while an xdotool command was running."""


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
        message = f"xdotool 执行失败：{' '.join(args)}\n{result.stdout}"
        lowered = result.stdout.lower()
        if "badwindow" in lowered or "invalid window" in lowered:
            raise WindowUnavailable(message)
        raise RuntimeError(message)
    return result.stdout.strip()


def _visible_window_ids() -> list[str]:
    seen: set[str] = set()
    for window_class in ("chromium", "google-chrome", "chrome"):
        result = subprocess.run(
            ["xdotool", "search", "--onlyvisible", "--class", window_class],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        if result.returncode != 0:
            continue
        seen.update(line.strip() for line in result.stdout.splitlines() if line.strip())
    if seen:
        return list(seen)

    result = subprocess.run(
        ["xdotool", "search", "--onlyvisible", ".*"],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if result.returncode != 0:
        return []
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def find_window(title: str | tuple[str, ...] | None = None) -> tuple[str, str] | None:
    titles = (title,) if isinstance(title, str) else title
    for window_id in reversed(_visible_window_ids()):
        result = subprocess.run(
            ["xdotool", "getwindowname", window_id],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        if result.returncode:
            continue
        window_title = result.stdout.strip()
        if titles and not any(candidate in window_title for candidate in titles):
            continue
        return window_id, window_title
    return None


def _recording_exit_error(process: subprocess.Popen[str]) -> RuntimeError:
    output, _ = process.communicate()
    return RuntimeError(f"录制命令提前退出（{process.returncode}）：\n{output}")


def wait_for_window(process: subprocess.Popen[str], title: str) -> str:
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise _recording_exit_error(process)
        found = find_window(title)
        if found is not None:
            return found[0]
        time.sleep(0.1)
    raise RuntimeError(f"等待 Chromium 窗口超时：{title}")


def focus_window(process: subprocess.Popen[str], title: str | tuple[str, ...]) -> str:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise _recording_exit_error(process)
        found = find_window(title)
        if found is None:
            time.sleep(0.1)
            continue
        try:
            xdotool("windowfocus", "--sync", found[0])
            return found[0]
        except WindowUnavailable:
            time.sleep(0.05)
    raise RuntimeError(f"等待 Chromium 窗口可用超时：{title}")


def run_window_command(
    process: subprocess.Popen[str], title: str | tuple[str, ...], *args: str
) -> str:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        focus_window(process, title)
        try:
            return xdotool(*args)
        except WindowUnavailable:
            time.sleep(0.05)
    raise RuntimeError(f"Chromium 窗口在执行操作时反复消失：{' '.join(args)}")


def close_recording_browser(
    process: subprocess.Popen[str], titles: tuple[str, ...]
) -> None:
    deadline = time.monotonic() + 5
    while process.poll() is None and time.monotonic() < deadline:
        found = find_window(titles)
        if found is None:
            time.sleep(0.1)
            continue
        try:
            xdotool("windowclose", found[0])
            return
        except WindowUnavailable:
            time.sleep(0.05)


def stop_recording(
    process: subprocess.Popen[str],
    *,
    recipe_path: Path | None = None,
    close_browser: Callable[[], None] | None = None,
) -> str:
    close_error: Exception | None = None
    if process.poll() is None and close_browser is not None:
        try:
            close_browser()
        except Exception as exc:
            close_error = exc

    output = ""
    try:
        output, _ = process.communicate(timeout=8)
    except subprocess.TimeoutExpired:
        if process.poll() is None:
            try:
                process.send_signal(signal.SIGINT)
            except ProcessLookupError:
                pass
        try:
            output, _ = process.communicate(timeout=8)
        except subprocess.TimeoutExpired:
            if process.poll() is None:
                process.terminate()
            try:
                output, _ = process.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                if process.poll() is None:
                    process.kill()
                output, _ = process.communicate()
            if process.returncode is None:
                raise RuntimeError(f"录制命令未能正常结束：\n{output}")

    if process.returncode and (recipe_path is None or not recipe_path.is_file()):
        raise RuntimeError(f"录制命令失败（{process.returncode}）：\n{output}")
    if close_error is not None and process.returncode is None:
        raise RuntimeError(f"关闭录制浏览器失败：{close_error}\n{output}")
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
    workspace = Path(tempfile.mkdtemp(prefix="browser-pilot-action-recorder-"))
    recorder_process: subprocess.Popen[str] | None = None
    recipe_path: Path | None = None
    record_output = ""
    success = False
    failure: BaseException | None = None
    recording_failure: BaseException | None = None
    try:
        profile = workspace / "profile"
        recipe_name = "smoke-form"
        recipe_path = profile / "recipes" / f"{recipe_name}.json"
        recording_log = workspace / "recording.log"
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
            try:
                wait_for_window(recorder_process, "录制测试")
                run_window_command(
                    recorder_process, "录制测试", "key", "--clearmodifiers", "ctrl+l"
                )
                run_window_command(
                    recorder_process, "录制测试", "key", "--clearmodifiers", "Escape"
                )
                run_window_command(
                    recorder_process, "录制测试", "key", "--clearmodifiers", "Tab"
                )
                run_window_command(
                    recorder_process, "录制测试", "key", "--clearmodifiers", "Return"
                )
                try:
                    wait_for_window(recorder_process, "测试表单")
                except RuntimeError as exc:
                    found = find_window()
                    current_title = found[1] if found is not None else "<窗口已关闭>"
                    raise RuntimeError(
                        f"浏览器未通过键盘激活链接导航到表单，当前标题：{current_title}"
                    ) from exc

                run_window_command(
                    recorder_process, "测试表单", "key", "--clearmodifiers", "Tab"
                )
                run_window_command(
                    recorder_process,
                    "测试表单",
                    "type",
                    "--clearmodifiers",
                    "--delay",
                    "15",
                    "Smoke Applicant",
                )
                run_window_command(
                    recorder_process, "测试表单", "key", "--clearmodifiers", "Tab"
                )
                run_window_command(
                    recorder_process, "测试表单", "key", "--clearmodifiers", "Home"
                )
                run_window_command(
                    recorder_process, "测试表单", "key", "--clearmodifiers", "Down"
                )
                run_window_command(
                    recorder_process, "测试表单", "key", "--clearmodifiers", "Down"
                )
                run_window_command(
                    recorder_process, "测试表单", "key", "--clearmodifiers", "Return"
                )
                run_window_command(
                    recorder_process, "测试表单", "key", "--clearmodifiers", "Escape"
                )
                run_window_command(
                    recorder_process,
                    "测试表单",
                    "keydown",
                    "ctrl",
                    "keydown",
                    "alt",
                    "keydown",
                    "shift",
                    "key",
                    "s",
                    "keyup",
                    "s",
                    "keyup",
                    "shift",
                    "keyup",
                    "alt",
                    "keyup",
                    "ctrl",
                )
                time.sleep(0.2)
                run_window_command(
                    recorder_process, "测试表单", "key", "--clearmodifiers", "Tab"
                )
                run_window_command(
                    recorder_process, "测试表单", "key", "--clearmodifiers", "Return"
                )

                submission_deadline = time.monotonic() + 10
                while time.monotonic() < submission_deadline and not server.submissions:
                    time.sleep(0.05)
                if not server.submissions:
                    raise RuntimeError("真实浏览器操作未提交本地表单")
            except BaseException as exc:
                recording_failure = exc
                raise
            finally:
                try:
                    record_output = stop_recording(
                        recorder_process,
                        recipe_path=recipe_path,
                        close_browser=lambda: close_recording_browser(
                            recorder_process,
                            ("录制测试", "测试表单", "提交成功"),
                        ),
                    )
                except BaseException as cleanup_error:
                    if recording_failure is not None:
                        print(
                            f"录制清理失败（保留原始错误）：{cleanup_error}",
                            file=sys.stderr,
                        )
                    else:
                        raise
                finally:
                    recording_log.write_text(record_output, encoding="utf-8")
                    recording_log.chmod(0o600)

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
        except BaseException as exc:
            failure = exc
            error_log = workspace / "error.log"
            error_log.write_text(
                "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)),
                encoding="utf-8",
            )
            error_log.chmod(0o600)
            raise
        success = True
    finally:
        if recorder_process is not None and recorder_process.poll() is None:
            try:
                fallback_output = stop_recording(
                    recorder_process,
                    recipe_path=recipe_path,
                    close_browser=lambda: close_recording_browser(
                        recorder_process,
                        ("录制测试", "测试表单", "提交成功"),
                    ),
                )
                if fallback_output:
                    record_output = f"{record_output}\n{fallback_output}".strip()
                    recording_log = workspace / "recording.log"
                    recording_log.write_text(record_output, encoding="utf-8")
                    recording_log.chmod(0o600)
            except BaseException as cleanup_error:
                if failure is None:
                    failure = cleanup_error
                    raise
                print(f"录制子进程清理失败：{cleanup_error}", file=sys.stderr)
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        if success and failure is None:
            shutil.rmtree(workspace)
        else:
            if failure is not None and not (workspace / "error.log").exists():
                error_log = workspace / "error.log"
                error_log.write_text(
                    "".join(
                        traceback.format_exception(
                            type(failure), failure, failure.__traceback__
                        )
                    ),
                    encoding="utf-8",
                )
                error_log.chmod(0o600)
            print(f"录制烟测失败，保留现场目录：{workspace}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
