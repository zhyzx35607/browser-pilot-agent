"""Serve a local form for trying the Browser Pilot recorder."""

from __future__ import annotations

import argparse
import html
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs


PAGE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Browser Pilot recorder fixture</title>
  <style>
    body { font: 16px/1.5 system-ui, sans-serif; margin: 3rem auto; max-width: 42rem; padding: 0 1rem; }
    label { display: block; margin: 1rem 0; }
    input, select, textarea { box-sizing: border-box; display: block; margin-top: .3rem; padding: .5rem; width: 100%; }
    button { padding: .6rem 1rem; }
  </style>
</head>
<body>
  <main>
    <h1>Project request</h1>
    <form action="/submit" method="post">
      <label>Name <input name="name" autocomplete="name" required></label>
      <label>Email <input name="email" type="email" autocomplete="email" required></label>
      <label>Category
        <select name="category" required>
          <option value="">Choose a category</option>
          <option value="research">Research</option>
          <option value="support">Support</option>
        </select>
      </label>
      <label>Details <textarea name="details" rows="4" required></textarea></label>
      <button type="submit">Send request</button>
    </form>
  </main>
</body>
</html>
"""


def make_handler(receipt_path: Path) -> type[BaseHTTPRequestHandler]:
    class FixtureHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path not in ("/", "/favicon.ico"):
                self.send_error(404)
                return
            body = PAGE.encode("utf-8") if self.path == "/" else b""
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
            submission = {key: values[-1] if values else "" for key, values in fields.items()}
            receipt_path.parent.mkdir(parents=True, exist_ok=True)
            receipt_path.write_text(json.dumps(submission, indent=2) + "\n", encoding="utf-8")

            value = html.escape(submission.get("details", ""))
            category = html.escape(submission.get("category", ""))
            body = (
                "<!doctype html><html lang='en'><meta charset='utf-8'>"
                "<title>Request received</title><main>"
                "<h1 id='confirmation'>Request received</h1>"
                f"<p>Category: <span id='submitted-category'>{category}</span></p>"
                f"<p id='submitted-value'>{value}</p>"
                "</main></html>"
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            return

    return FixtureHandler


def main() -> None:
    parser = argparse.ArgumentParser(description="Serve the Browser Pilot recorder form fixture")
    parser.add_argument("--host", default="127.0.0.1", help="bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="port (default: 8765, use 0 for an available port)")
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("results/recorder-fixture/submission.json"),
        help="where the accepted form values are written",
    )
    args = parser.parse_args()
    receipt_path = args.out.resolve()
    server = ThreadingHTTPServer((args.host, args.port), make_handler(receipt_path))
    print(f"Fixture ready at http://{args.host}:{server.server_port}/")
    print(f"Submitted values will be saved to {receipt_path}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopping fixture server")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
