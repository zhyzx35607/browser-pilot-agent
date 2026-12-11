#!/usr/bin/env python3
"""Exercise named sessions through a real headed Chromium login and CLI run."""

from __future__ import annotations

import json
import os
import re
import secrets
import selectors
import stat
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

ROOT = Path(__file__).resolve().parents[1]
SESSION_NAME = "smoke-login"


def handler_for(
    cookie_value: str,
    login_completed: threading.Event,
    load_completed: threading.Event,
    storage_state_loaded: threading.Event,
):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, _format: str, *args: object) -> None:
            pass

        def _respond(
            self,
            status: int,
            body: str,
            *,
            headers: tuple[tuple[str, str], ...] = (),
        ) -> None:
            encoded = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            for name, value in headers:
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(encoded)

        def do_GET(self) -> None:
            if self.path == "/login":
                self._respond(
                    200,
                    """<!doctype html><title>Session Smoke Login</title>
                    <form method="post" action="/login">
                      <label>User <input name="username" autofocus></label>
                      <label>Password <input name="password" type="password"></label>
                      <button type="submit">Sign in</button>
                    </form>""",
                )
                return
            if self.path == "/welcome":
                self._respond(200, "<title>Session Smoke Welcome</title><p>Signed in</p>")
                return
            if self.path.startswith("/protected"):
                try:
                    cookies = SimpleCookie(self.headers.get("Cookie", ""))
                except Exception:
                    cookies = SimpleCookie()
                auth_cookie = cookies.get("pilot_session")
                if auth_cookie is None or auth_cookie.value != cookie_value:
                    self._respond(401, "<p id='status'>Anonymous</p>")
                    return
                if self.path == "/protected?via=cli-load":
                    load_completed.set()
                if self.path == "/protected?via=storage-state":
                    storage_state_loaded.set()
                self._respond(
                    200,
                    "<title>Protected Page</title><p id='status'>Authenticated</p>",
                )
                return
            self._respond(404, "Not found")

        def do_POST(self) -> None:
            if self.path != "/login":
                self._respond(404, "Not found")
                return
            length = int(self.headers.get("Content-Length", "0"))
            fields = parse_qs(self.rfile.read(length).decode("utf-8"))
            if fields.get("username") != ["smoke-user"] or fields.get("password") != [
                "smoke-password"
            ]:
                self._respond(403, "Login failed")
                return
            login_completed.set()
            self._respond(
                303,
                "Signed in",
                headers=(
                    ("Set-Cookie", f"pilot_session={cookie_value}; HttpOnly; Path=/; SameSite=Lax"),
                    ("Location", "/welcome"),
                ),
            )

    return Handler


def run_cli(args: list[str], *, env: dict[str, str], cookie_value: str) -> str:
    result = subprocess.run(
        [sys.executable, "-m", "browser_pilot.cli", *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    output = result.stdout + result.stderr
    if cookie_value in output:
        raise RuntimeError("CLI output exposed the temporary smoke cookie")
    if result.returncode:
        raise RuntimeError(f"browser-pilot {' '.join(args)} failed:\n{output}")
    return output


def save_after_manual_login(
    *,
    url: str,
    profile: Path,
    env: dict[str, str],
    login_completed: threading.Event,
    export_path: Path | None = None,
) -> str:
    if export_path is None:
        command = [
            "session",
            "save",
            SESSION_NAME,
            "--url",
            url,
            "--profile",
            str(profile),
        ]
    else:
        command = ["session", "export", str(export_path), "--url", url]
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "browser_pilot.cli",
            *command,
        ],
        cwd=ROOT,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    assert process.stdout is not None
    captured: list[str] = []
    prompt = "请在 Chromium 中完成登录"
    deadline = time.monotonic() + 60
    with selectors.DefaultSelector() as selector:
        selector.register(process.stdout, selectors.EVENT_READ)
        while time.monotonic() < deadline:
            if process.poll() is not None:
                break
            for key, _ in selector.select(timeout=0.25):
                line = key.fileobj.readline()
                if line:
                    captured.append(line)
                    if prompt in line:
                        break
            if captured and prompt in captured[-1]:
                break
        else:
            process.kill()
            output, _ = process.communicate()
            captured.append(output)
            raise RuntimeError("headed Chromium did not reach the manual-login prompt")

    if not captured or prompt not in captured[-1]:
        output, _ = process.communicate(timeout=10)
        captured.append(output)
        raise RuntimeError("session save exited before opening its login prompt")

    window = subprocess.run(
        ["xdotool", "search", "--sync", "--onlyvisible", "--name", "Session Smoke Login"],
        capture_output=True,
        text=True,
        check=True,
        timeout=20,
    ).stdout.splitlines()[0]
    commands = [
        ["xdotool", "windowfocus", "--sync", window],
        ["xdotool", "type", "--window", window, "--delay", "20", "smoke-user"],
        ["xdotool", "key", "--window", window, "Tab"],
        ["xdotool", "type", "--window", window, "--delay", "20", "smoke-password"],
        ["xdotool", "key", "--window", window, "Return"],
    ]
    for command in commands:
        subprocess.run(command, check=True, capture_output=True, timeout=10)
    if not login_completed.wait(timeout=20):
        process.kill()
        output, _ = process.communicate()
        captured.append(output)
        raise RuntimeError("manual Chromium form submission did not authenticate")

    assert process.stdin is not None
    process.stdin.write("\n")
    process.stdin.flush()
    output, _ = process.communicate(timeout=45)
    captured.append(output)
    return "".join(captured)


def load_saved_session(
    *,
    url: str,
    profile: Path,
    env: dict[str, str],
    cookie_value: str,
    load_completed: threading.Event,
) -> None:
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "browser_pilot.cli",
            "session",
            "load",
            SESSION_NAME,
            "--url",
            url,
            "--profile",
            str(profile),
        ],
        cwd=ROOT,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        if not load_completed.wait(timeout=30):
            raise RuntimeError("session load did not restore the authenticated cookie")
        assert process.stdin is not None
        process.stdin.write("\n")
        process.stdin.flush()
        output, _ = process.communicate(timeout=45)
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()

    if process.returncode:
        raise RuntimeError(f"session load failed:\n{output}")
    if cookie_value in output:
        raise RuntimeError("session load output exposed the temporary smoke cookie")
    if "已在 Chromium 中加载会话" not in output:
        raise RuntimeError("session load did not report that the session opened")


def listed_timestamp(output: str) -> datetime:
    match = re.search(rf"^{re.escape(SESSION_NAME)} \| (.+)$", output, re.MULTILINE)
    if not match:
        raise RuntimeError(f"session list omitted {SESSION_NAME!r}")
    updated_at = datetime.fromisoformat(match.group(1))
    if updated_at.tzinfo is None or updated_at.utcoffset().total_seconds() != 0:
        raise RuntimeError("session list timestamp was not timezone-aware UTC")
    return updated_at


def main() -> int:
    if not os.environ.get("DISPLAY"):
        raise RuntimeError("run this real-browser smoke under xvfb-run")
    cookie_value = secrets.token_urlsafe(24)
    login_completed = threading.Event()
    load_completed = threading.Event()
    storage_state_loaded = threading.Event()
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0),
        handler_for(
            cookie_value, login_completed, load_completed, storage_state_loaded
        ),
    )
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    try:
        base_url = f"http://127.0.0.1:{server.server_port}"
        with tempfile.TemporaryDirectory(prefix="browser-pilot-session-smoke-") as temp:
            work = Path(temp)
            profile = work / "profile"
            env = os.environ.copy()
            env["BROWSER_PILOT_PROFILE"] = str(profile)
            before_save = datetime.now(timezone.utc)
            save_output = save_after_manual_login(
                url=f"{base_url}/login",
                profile=profile,
                env=env,
                login_completed=login_completed,
            )
            save_match = re.search(
                rf"已保存会话：{re.escape(SESSION_NAME)} \| (.+)", save_output
            )
            if not save_match:
                raise RuntimeError("session save did not report the saved name and time")

            state_path = profile / "saved_sessions" / f"{SESSION_NAME}.json"
            if not state_path.is_file() or stat.S_IMODE(state_path.stat().st_mode) != 0o600:
                raise RuntimeError("session state was missing or did not have mode 0600")

            listing = run_cli(
                ["session", "list", "--profile", str(profile)],
                env=env,
                cookie_value=cookie_value,
            )
            saved_at = listed_timestamp(listing)
            if saved_at != datetime.fromisoformat(save_match.group(1)):
                raise RuntimeError("save and list timestamps did not match")
            if saved_at < before_save or saved_at > datetime.now(timezone.utc):
                raise RuntimeError("listed update time was outside the save interval")

            recipe = work / "protected-page.yaml"
            recipe.write_text(
                "name: saved-session smoke\n"
                "steps:\n"
                "  - navigate:\n"
                f"      url: {json.dumps(base_url + '/protected')}\n"
                "  - assert:\n"
                "      selector: '#status'\n"
                "      text: Authenticated\n",
                encoding="utf-8",
            )
            run_cli(
                [
                    "run",
                    str(recipe),
                    "--session",
                    SESSION_NAME,
                    "--profile",
                    str(profile),
                    "--out",
                    str(work / "results"),
                ],
                env=env,
                cookie_value=cookie_value,
            )

            load_saved_session(
                url=f"{base_url}/protected?via=cli-load",
                profile=profile,
                env=env,
                cookie_value=cookie_value,
                load_completed=load_completed,
            )

            exported_state_path = (work / "exported-state.json").resolve()
            login_completed.clear()
            export_output = save_after_manual_login(
                url=f"{base_url}/login",
                profile=profile,
                env=env,
                login_completed=login_completed,
                export_path=exported_state_path,
            )
            if str(exported_state_path) not in export_output:
                raise RuntimeError("session export did not report the absolute file path")
            site_domain = base_url.split("://", 1)[1].split(":", 1)[0]
            if site_domain not in export_output:
                raise RuntimeError("session export did not report the website domain")
            if cookie_value in export_output:
                raise RuntimeError("session export output exposed the temporary smoke cookie")
            if not exported_state_path.is_file():
                raise RuntimeError("session export did not create the storage-state file")

            storage_recipe = work / "storage-state-page.yaml"
            storage_recipe.write_text(
                "name: storage-state smoke\n"
                "steps:\n"
                "  - navigate:\n"
                f"      url: {json.dumps(base_url + '/protected?via=storage-state')}\n"
                "  - assert:\n"
                "      selector: '#status'\n"
                "      text: Authenticated\n",
                encoding="utf-8",
            )
            run_cli(
                [
                    "run",
                    str(storage_recipe),
                    "--storage-state",
                    str(exported_state_path),
                    "--out",
                    str(work / "storage-state-results"),
                ],
                env=env,
                cookie_value=cookie_value,
            )
            if not storage_state_loaded.wait(timeout=2):
                raise RuntimeError("run --storage-state did not authenticate on the protected page")

            run_cli(
                ["session", "delete", SESSION_NAME, "--profile", str(profile)],
                env=env,
                cookie_value=cookie_value,
            )
            remaining = run_cli(
                ["session", "list", "--profile", str(profile)],
                env=env,
                cookie_value=cookie_value,
            )
            if "没有已保存的会话" not in remaining or state_path.exists():
                raise RuntimeError("session delete did not remove the saved state")

            print(f"PASS headed manual login and session save: {SESSION_NAME}")
            print(f"PASS session list update time: {saved_at.isoformat()} (UTC)")
            print("PASS headless recipe restored the HttpOnly login cookie")
            print("PASS session load command restored the HttpOnly login cookie")
            print("PASS session export reported the absolute path and website domain")
            print("PASS run --storage-state restored the HttpOnly login cookie after export browser closed")
            print("PASS session delete removed the state and left the list empty")
            print("PASS temporary cookie value was absent from all CLI output")
    finally:
        server.shutdown()
        server_thread.join(timeout=5)
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
