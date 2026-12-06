"""Serve the local form-fill review example and count actual submissions."""

from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlsplit


FORM = Path(__file__).with_name("form.html").read_text(encoding="utf-8")


class FormHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if path == "/session/start":
            self.send_response(302)
            self.send_header(
                "Set-Cookie",
                "form-fill-demo-session=authenticated; Path=/; Max-Age=3600; HttpOnly; SameSite=Lax",
            )
            self.send_header("Location", "/")
            self.end_headers()
        elif path == "/status.json":
            self._send_json({"submission_count": self.server.submission_count})
        elif path == "/":
            if "form-fill-demo-session=authenticated" not in self.headers.get("Cookie", ""):
                self.send_response(403)
                self.end_headers()
                self.wfile.write(b"Open /session/start once to establish the demo session.\n")
                return
            status = "Authenticated demo session reused from this browser profile."
            page = FORM.replace("%%SESSION_STATUS%%", status)
            page = page.replace("%%SUBMISSION_COUNT%%", str(self.server.submission_count))
            self._send_html(page)
        else:
            self.send_error(404)

    def do_POST(self) -> None:
        if urlsplit(self.path).path != "/submit":
            self.send_error(404)
            return
        content_length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(content_length)
        self.server.submission_count += 1
        self.send_response(303)
        self.send_header("Location", "/")
        self.end_headers()

    def _send_html(self, page: str) -> None:
        body = page.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, value: dict[str, int]) -> None:
        body = json.dumps(value).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class FormServer(HTTPServer):
    submission_count = 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    server = FormServer((args.host, args.port), FormHandler)
    print(f"Form-fill example listening on http://{args.host}:{args.port}")
    print("Press Ctrl-C to stop the server.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
