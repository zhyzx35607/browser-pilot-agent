import json
import os
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qs

from playwright.sync_api import sync_playwright

from browser_pilot.action_recorder import ActionRecorder
from browser_pilot.recipe_recorder import RecipeStore
from examples.recorder.server import make_handler


def test_record_export_edit_and_run_standalone_script(tmp_path: Path) -> None:
    receipt = tmp_path / "submission.json"
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(receipt))
    server_thread = Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    events: list[dict[str, object]] = []
    recording = {
        "name": "Sample Applicant",
        "email": "recorded" + "@" + "example.test",
        "category": "research",
        "details": "Recorded details",
    }

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page()
            recorder = ActionRecorder(page).start(
                lambda _source, event: events.append(dict(event))
            )
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            page.get_by_label("姓名").fill(recording["name"])
            page.get_by_label("邮箱").fill(recording["email"])
            page.get_by_label("类别").select_option(recording["category"])
            page.get_by_label("详情").fill(recording["details"])
            page.get_by_role("button", name="提交申请").click()
            page.locator("#confirmation").wait_for()
            page.locator("#confirmation").hover()
            page.keyboard.press("Control+Alt+Shift+w")
            page.keyboard.press("Control+Alt+Shift+a")
            page.keyboard.press("Control+Alt+Shift+e")
            page.keyboard.press("Control+Alt+Shift+s")
            page.wait_for_timeout(50)
            recorder.stop()
            browser.close()

        assert json.loads(receipt.read_text(encoding="utf-8")) == recording

        steps = []
        for event in events:
            action = event.get("type")
            if action == "navigate":
                if steps and next(iter(steps[-1])) in {"click", "fill", "select"}:
                    continue
                steps.append(
                    {
                        "navigate": {
                            "url": event["url"],
                            "wait_until": "domcontentloaded",
                        }
                    }
                )
            elif action in {"fill", "select", "click"}:
                config = {"selector": event["selector"]}
                if action in {"fill", "select"}:
                    config["value"] = event.get("value", "")
                steps.append({str(action): config})
            elif action in {"wait-for", "assert", "extract"}:
                config = {"selector": event["selector"]}
                if action == "wait-for":
                    config["state"] = event.get("state", "visible")
                elif action == "assert":
                    config["visible"] = event.get("visible", True)
                else:
                    config.update(
                        {"name": "confirmation-text", "fields": {"text": "text"}}
                    )
                steps.append({str(action): config})
            elif action == "screenshot":
                steps.append(
                    {"screenshot": {"name": "recipe-replay.png", "full_page": True}}
                )

        action_names = [next(iter(step)) for step in steps]
        assert action_names.count("fill") == 3
        assert "select" in action_names
        assert "click" in action_names
        assert {"wait-for", "assert", "extract", "screenshot"}.issubset(action_names)
        assert action_names[0] == "navigate"

        details_step = next(
            step["fill"]
            for step in steps
            if "fill" in step and "details" in step["fill"]["selector"]
        )
        details_step["selector"] = "textarea[name='details']"
        details_step["value"] = "Edited before script export"

        profile = tmp_path / "profile"
        RecipeStore(profile).save("recorded-application", {"steps": steps})
        script_path = tmp_path / "recorded-application.py"
        browser_pilot = Path(sys.executable).with_name("browser-pilot")
        assert browser_pilot.is_file(), (
            "browser-pilot CLI must be installed in the test environment"
        )
        environment = {**os.environ, "BROWSER_PILOT_PROFILE": str(profile)}
        exported = subprocess.run(
            [
                str(browser_pilot),
                "recipe",
                "script",
                "recorded-application",
                "--profile",
                str(profile),
                "--out",
                str(script_path),
            ],
            cwd=tmp_path,
            env=environment,
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        )
        assert "已导出 Playwright 脚本" in exported.stdout
        assert "textarea[name='details']" in script_path.read_text(encoding="utf-8")

        receipt.unlink()
        replayed = subprocess.run(
            [sys.executable, str(script_path)],
            cwd=tmp_path,
            env=environment,
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        )

        expected = {**recording, "details": "Edited before script export"}
        assert json.loads(receipt.read_text(encoding="utf-8")) == expected
        assert replayed.stdout.count("步骤") == len(steps)
        assert "截图已保存" in replayed.stdout
        screenshot = tmp_path / "results" / "recipe-replay.png"
        assert screenshot.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    finally:
        server.shutdown()
        server.server_close()
        server_thread.join(timeout=2)


def test_exported_parameterized_script_accepts_new_inputs_and_requires_all(
    tmp_path: Path,
) -> None:
    submissions: list[dict[str, str]] = []

    class RecordingHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/favicon.ico":
                body = b""
            elif self.path == "/":
                body = b"""<!doctype html><form action='/submit' method='post'>
<label>Name <input name='name' required></label>
<label>Email <input name='email' type='email' required></label>
<label>Category <select name='category' required>
<option value=''>Choose one</option><option value='research'>Research</option>
<option value='support'>Support</option></select></label>
<label>Details <textarea name='details' required></textarea></label>
<button type='submit'>Submit</button></form>"""
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:
            if self.path != "/submit":
                self.send_error(404)
                return
            length = int(self.headers.get("Content-Length", "0"))
            encoded = self.rfile.read(length).decode("utf-8")
            fields = parse_qs(encoded, keep_blank_values=True)
            submissions.append(
                {key: values[-1] if values else "" for key, values in fields.items()}
            )
            body = b"submitted"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            del format, args

    server = ThreadingHTTPServer(("127.0.0.1", 0), RecordingHandler)
    server_thread = Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    profile = tmp_path / "profile"
    script_path = tmp_path / "parameterized-application.py"
    steps = [
        {
            "navigate": {
                "url": f"http://127.0.0.1:{server.server_port}/",
                "wait_until": "domcontentloaded",
            }
        },
        {
            "fill": {
                "selector": 'input[name="name"]',
                "value": "{{param:name}}",
            }
        },
        {
            "fill": {
                "selector": 'input[name="email"]',
                "value": "{{param:email}}",
            }
        },
        {
            "select": {
                "selector": 'select[name="category"]',
                "value": "{{param:category}}",
            }
        },
        {
            "fill": {
                "selector": 'textarea[name="details"]',
                "value": "{{param:details}}",
            }
        },
        {"click": {"selector": "button[type='submit']"}},
    ]

    try:
        RecipeStore(profile).save("parameterized-application", {"steps": steps})
        browser_pilot = Path(sys.executable).with_name("browser-pilot")
        assert browser_pilot.is_file(), (
            "browser-pilot CLI must be installed in the test environment"
        )
        environment = {**os.environ, "BROWSER_PILOT_PROFILE": str(profile)}
        exported = subprocess.run(
            [
                str(browser_pilot),
                "recipe",
                "script",
                "parameterized-application",
                "--profile",
                str(profile),
                "--out",
                str(script_path),
            ],
            cwd=tmp_path,
            env=environment,
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        )
        assert "已导出 Playwright 脚本" in exported.stdout
        script_text = script_path.read_text(encoding="utf-8")
        assert "{{param:name}}" in script_text
        assert "{{param:email}}" in script_text

        script_help = subprocess.run(
            [sys.executable, str(script_path), "--help"],
            cwd=tmp_path,
            env=environment,
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        ).stdout
        assert "必填参数：category、details、email、name" in script_help
        assert "--param 键=值" in script_help
        assert "重复键以后者为准" in script_help

        inputs_a = {
            "name": "Input Replay Applicant A",
            "email": "input-a@example.test",
            "category": "research",
            "details": "First parameterized submission.",
        }
        inputs_b = {
            "name": "Input Replay Applicant B",
            "email": "input-b@example.test",
            "category": "support",
            "details": "Second parameterized submission.",
        }

        def run_exported_script(
            inputs: dict[str, str], *, padded_name: str | None = None
        ) -> subprocess.CompletedProcess[str]:
            arguments = [sys.executable, str(script_path)]
            for name, value in inputs.items():
                argument_name = f" {name} " if name == padded_name else name
                arguments.extend(("--param", f"{argument_name}={value}"))
            return subprocess.run(
                arguments,
                cwd=tmp_path,
                env=environment,
                capture_output=True,
                text=True,
                check=False,
                timeout=60,
            )

        replayed_a = run_exported_script(inputs_a, padded_name="name")
        assert replayed_a.returncode == 0, replayed_a.stderr
        assert submissions == [inputs_a]

        replayed_b = run_exported_script(inputs_b)
        assert replayed_b.returncode == 0, replayed_b.stderr
        assert submissions == [inputs_a, inputs_b]

        missing_inputs = dict(inputs_b)
        missing_inputs.pop("email")
        missing = run_exported_script(missing_inputs)
        assert missing.returncode == 2
        assert "email" in missing.stderr
        assert submissions == [inputs_a, inputs_b]
    finally:
        server.shutdown()
        server.server_close()
        server_thread.join(timeout=2)
