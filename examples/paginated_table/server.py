#!/usr/bin/env python3
"""启动动态三页商品表示例站。"""

from __future__ import annotations

import argparse
import http.server
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

EXAMPLE_DIR = Path(__file__).resolve().parent
ORDERS = (
    (
        {
            "商品": "青瓷茶杯",
            "分类": "厨房用品, 茶具",
            "说明": "釉面细腻，适合日常使用。\n手工制作。",
            "编号": "CN-001",
        },
        {
            "商品": "棉麻餐垫",
            "分类": "家居",
            "说明": "可水洗，晾干后使用。",
            "编号": "CN-002",
        },
    ),
    (
        {
            "商品": "青瓷茶杯",
            "分类": "厨房用品, 茶具",
            "说明": "釉面细腻，适合日常使用。\n手工制作。",
            "编号": "CN-001",
        },
        {
            "商品": "手工茶巾",
            "分类": "家纺",
            "说明": "吸水性好，适合茶席。",
            "编号": "CN-003",
        },
    ),
    (
        {
            "商品": "春日花瓶",
            "分类": "家居, 装饰",
            "说明": "瓶口较窄，适合单枝花。",
            "编号": "CN-004",
        },
        {
            "商品": "点心碟",
            "分类": "餐具",
            "说明": "适合摆放小份点心。",
            "编号": "CN-005",
        },
    ),
)


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, directory=str(EXAMPLE_DIR), **kwargs)

    def do_GET(self) -> None:
        request = urlsplit(self.path)
        if request.path == "/api/orders":
            self._serve_orders(request.query)
            return
        super().do_GET()

    def _serve_orders(self, query_string: str) -> None:
        raw_page = parse_qs(query_string).get("page", [""])[0]
        try:
            page = int(raw_page)
        except ValueError:
            self._send_json(400, {"error": "page 必须是 1 到 3 的整数"})
            return
        if not 1 <= page <= len(ORDERS):
            self._send_json(404, {"error": "请求的页码不存在"})
            return
        self._send_json(
            200,
            {"page": page, "page_count": len(ORDERS), "rows": ORDERS[page - 1]},
        )

    def _send_json(self, status: int, payload: object) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1）")
    parser.add_argument("--port", type=int, default=8765, help="监听端口（默认 8765）")
    args = parser.parse_args()

    server = http.server.ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"示例站已启动：http://{args.host}:{server.server_address[1]}/")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
