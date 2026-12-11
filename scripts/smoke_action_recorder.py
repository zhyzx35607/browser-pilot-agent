#!/usr/bin/env python3
"""Run a local Browser Pilot recording and replay smoke test."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

import yaml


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
<title>录制测试</title><a id="open-form" href="/form">开始填写</a>
<script>
if (window.__browserPilotRecorderInstalled) {
  setTimeout(() => document.querySelector('#open-form').click(), 150);
}
</script></html>"""
            )
        elif path == "/form":
            self._html(
                """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<title>测试表单</title><form action="/done" method="post">
<label for="full-name">姓名</label><input id="full-name" name="full_name">
<label for="plan">方案</label><select id="plan" name="plan">
<option value="">请选择</option><option value="starter">入门版</option>
<option value="team">团队版</option></select>
<button id="submit-form" type="submit">提交申请</button></form>
<script>
if (window.__browserPilotRecorderInstalled) {
  setTimeout(() => {
    const name = document.querySelector('#full-name');
    name.focus();
    name.value = '测试样例';
    name.dispatchEvent(new Event('input', {bubbles: true}));
    name.dispatchEvent(new Event('change', {bubbles: true}));
    const plan = document.querySelector('#plan');
    plan.value = 'team';
    plan.dispatchEvent(new Event('change', {bubbles: true}));
    document.querySelector('#submit-form').click();
  }, 150);
}
</script></html>"""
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
        [sys.executable, "-m", "browser_pilot.cli", *args],
        cwd=ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(f"命令执行失败（{result.returncode}）：\n{result.stdout}")
    return result.stdout


def main() -> int:
    server = FormServer()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_port}"
    try:
        with tempfile.TemporaryDirectory(prefix="browser-pilot-action-recorder-") as temp:
            workspace = Path(temp)
            profile = workspace / "profile"
            recipe_name = "smoke-form"
            record_output = run_cli(
                "recipe", "record", recipe_name, base_url + "/",
                "--profile", str(profile), "--headless", "--stop-after", "2.5",
            )
            recipe_path = profile / "recipes" / f"{recipe_name}.yaml"
            recipe = yaml.safe_load(recipe_path.read_text(encoding="utf-8"))
            actions = [next(iter(step)) for step in recipe["steps"]]
            required = {"navigate", "click", "fill", "select"}
            missing = required.difference(actions)
            if missing:
                raise RuntimeError(
                    f"录制缺少动作 {sorted(missing)}，实际动作：{actions}\n{record_output}"
                )

            recorded_value = "测试样例"
            edited_value = "编辑后的样例"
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
                yaml.safe_dump(recipe, allow_unicode=True, sort_keys=False),
                encoding="utf-8",
            )
            recipe_path.chmod(0o600)
            if not server.submissions or server.submissions[0].get("full_name") != recorded_value:
                raise RuntimeError(f"录制操作提交结果不符：{server.submissions}")

            replay_output = run_cli(
                "recipe", "run", recipe_name,
                "--profile", str(profile), "--out", str(workspace / "results"),
            )
            if len(server.submissions) < 2:
                raise RuntimeError(f"录制和重放未各自提交表单：{server.submissions}")
            recorded, replayed = server.submissions[:2]
            if recorded.get("full_name") != recorded_value or recorded.get("plan") != "team":
                raise RuntimeError(f"录制提交结果不符：{recorded}")
            if replayed.get("full_name") != edited_value or replayed.get("plan") != "team":
                raise RuntimeError(f"编辑后的重放结果不符：{replayed}")
            print("真实 CLI 录制与重放通过。")
            print(f"捕获步骤：{len(actions)}（{', '.join(actions)}）")
            print(f"已验证录制值 {recorded_value} 和编辑后重放值 {edited_value}，方案均为 team。")
            print(replay_output.strip())
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
