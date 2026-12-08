"""Serve a small local site for the ``browser-pilot check-links`` example."""

from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlsplit


PUBLIC = Path(__file__).with_name("public")


class LinkCheckHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if path == "/redirect-guide":
            self.send_response(302)
            self.send_header("Location", "/pages/guide.html")
            self.end_headers()
            return

        files = {
            "/": "index.html",
            "/pages/guide.html": "pages/guide.html",
            "/pages/policy.html": "pages/policy.html",
        }
        relative = files.get(path)
        if relative is None:
            body = "<!doctype html><html lang='zh-CN'><meta charset='utf-8'><title>页面未找到</title><h1>404 页面未找到</h1>".encode("utf-8")
            self.send_response(404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        body = (PUBLIC / relative).read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        print(f"{self.address_string()} - {format % args}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1", help="监听地址")
    parser.add_argument("--port", type=int, default=8765, help="监听端口")
    args = parser.parse_args()
    server = HTTPServer((args.host, args.port), LinkCheckHandler)
    print(f"失效链接示例站点：http://{args.host}:{args.port}/")
    print("按 Ctrl-C 停止服务。")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
