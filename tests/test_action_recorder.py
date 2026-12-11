from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qs, urlsplit

import yaml

from browser_pilot.recorder.session import capture_session
from browser_pilot.runner import run_recipe


class FormHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        path = urlsplit(self.path)
        if path.path == "/":
            page = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
            <a id="start" href="/form">打开表单</a>
            <script>
            if (window.__browserPilotRecorderInstalled) {
              setTimeout(() => document.querySelector('#start').click(), 120);
            }
            </script></html>"""
        elif path.path == "/form":
            page = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
            <form action="/done" method="get">
              <label>姓名 <input id="name" name="name"></label>
              <label>方案 <select id="plan" name="plan">
                <option value="">请选择</option><option value="basic">基础</option>
                <option value="pro">专业</option>
              </select></label>
              <button id="save" type="submit">保存</button>
            </form>
            <script>
            if (window.__browserPilotRecorderInstalled) {
              setTimeout(() => {
                const name = document.querySelector('#name');
                name.focus(); name.value = 'Ada Lovelace';
                name.dispatchEvent(new Event('input', {bubbles: true}));
                name.dispatchEvent(new Event('change', {bubbles: true}));
                const plan = document.querySelector('#plan');
                plan.value = 'pro';
                plan.dispatchEvent(new Event('change', {bubbles: true}));
                document.querySelector('#save').click();
              }, 120);
            }
            </script></html>"""
        elif path.path == "/done":
            query = parse_qs(path.query)
            name = query.get("name", [""])[-1]
            plan = query.get("plan", [""])[-1]
            page = f"<p id='receipt'>{name} / {plan}</p>"
        else:
            self.send_error(404)
            return

        body = page.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


def test_record_edit_and_replay_form_navigation(tmp_path: Path) -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 0), FormHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_port}"
    recipe_path = tmp_path / "recorded-form.yaml"
    try:
        capture_session(
            f"{base_url}/",
            recipe_path,
            headed=False,
            stop_after=2.5,
            recipe_name="recorded-form",
            profile=tmp_path / "profile",
        )
        recipe = yaml.safe_load(recipe_path.read_text(encoding="utf-8"))
        steps = recipe["steps"]
        actions = [next(iter(step)) for step in steps]
        assert actions.count("navigate") >= 1
        assert actions.count("click") == 2
        assert "fill" in actions
        assert "select" in actions

        fill_step = next(step["fill"] for step in steps if "fill" in step)
        fill_step["value"] = "Grace Hopper"
        recipe_path.write_text(
            yaml.safe_dump(recipe, allow_unicode=True), encoding="utf-8"
        )
        result = run_recipe(recipe_path, out=tmp_path / "replay")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

    query = parse_qs(urlsplit(result["url"]).query)
    assert query == {"name": ["Grace Hopper"], "plan": ["pro"]}
    assert any("Filled" in step for step in result["steps"])
    assert any("Clicked" in step for step in result["steps"])
