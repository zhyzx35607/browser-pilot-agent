"""Small local page for trying browser-pilot's linked-file downloads."""

from __future__ import annotations

import argparse
import http.cookies
import http.server
from pathlib import Path
from urllib.parse import parse_qs

ROOT = Path(__file__).resolve().parent
PUBLIC = ROOT / "public"
PROTECTED_REPORT = ROOT / "payloads" / "quarterly-report.pdf"
SESSION_COOKIE = "browser_pilot_demo_session"
SESSION_VALUE = "authenticated"


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, directory=str(PUBLIC), **kwargs)

    def do_GET(self) -> None:
        if self.path == "/attachments/quarterly-report":
            if not self._authenticated():
                self.send_error(401, "Sign in to access this attachment")
                return
            body = PROTECTED_REPORT.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header(
                "Content-Disposition", 'attachment; filename="quarterly-report.pdf"'
            )
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def do_POST(self) -> None:
        if self.path != "/login":
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", "0"))
        fields = parse_qs(self.rfile.read(length).decode("utf-8"))
        if fields.get("username") != ["demo"] or fields.get("password") != ["download"]:
            self.send_error(403, "Use the example credentials shown on the page")
            return
        self.send_response(303)
        self.send_header("Location", "/")
        self.send_header(
            "Set-Cookie",
            f"{SESSION_COOKIE}={SESSION_VALUE}; Path=/; HttpOnly; SameSite=Lax",
        )
        self.end_headers()

    def _authenticated(self) -> bool:
        cookies = http.cookies.SimpleCookie(self.headers.get("Cookie", ""))
        session = cookies.get(SESSION_COOKIE)
        return session is not None and session.value == SESSION_VALUE

    def log_message(self, format: str, *args: object) -> None:
        pass


def make_server(host: str = "127.0.0.1", port: int = 8765) -> http.server.ThreadingHTTPServer:
    return http.server.ThreadingHTTPServer((host, port), Handler)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    server = make_server(args.host, args.port)
    print(f"Linked-download example: http://{args.host}:{server.server_address[1]}/")
    print("Sign in with username demo and password download.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
