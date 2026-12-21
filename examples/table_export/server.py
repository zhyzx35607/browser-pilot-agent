"""启动本地分页商品表示例站。"""

from __future__ import annotations

import argparse
import http.server
import json
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

EXAMPLE_DIR = Path(__file__).resolve().parent
PAGE_SIZE = 2

ORDERS = (
    {
        "商品": "青瓷茶杯",
        "分类": "厨房用品, 茶具",
        "说明": '釉面细腻，"适合日常"\n使用。',
        "编号": "CN-001",
    },
    {
        "商品": "手工织巾",
        "分类": "家纺",
        "说明": '清洗前请先 "单独" 浸泡。',
        "编号": "CN-002",
    },
    {
        "商品": "春日花瓶",
        "分类": "家居",
        "说明": "瓶口较窄，适合放置\n单枝花。",
        "编号": "CN-003",
    },
    {
        "商品": "限定礼盒",
        "分类": "礼品, 节庆",
        "说明": '包装上印有 "春日限定" 字样。',
        "编号": "CN-004",
    },
    {
        "商品": "蓝釉餐盘",
        "分类": "厨房用品",
        "说明": "蓝白渐变，适合摆放甜点。",
        "编号": "CN-005",
    },
    {
        "商品": "旅行茶具",
        "分类": "户外",
        "说明": '收纳后仅 12 厘米，附赠 "便携袋"。',
        "编号": "CN-006",
    },
    {
        "商品": "手写卡片",
        "分类": "",
        "说明": "留空分类，供导出时检查空单元格。",
        "编号": "CN-007",
    },
)


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, directory=str(EXAMPLE_DIR), **kwargs)

    def do_GET(self) -> None:
        route = urlsplit(self.path).path
        if route == "/api/orders":
            self._serve_orders_api(urlsplit(self.path).query)
            return
        super().do_GET()

    def _serve_orders_api(self, query_string: str) -> None:
        time.sleep(0.15)
        query = parse_qs(query_string, keep_blank_values=True)
        raw_page = query.get("page", ["1"])[0]
        try:
            page = int(raw_page)
        except ValueError:
            self._send_json(
                400,
                {"error": "page 必须是从 1 开始的整数"},
            )
            return

        page_count = (len(ORDERS) + PAGE_SIZE - 1) // PAGE_SIZE
        if page < 1 or page > page_count:
            self._send_json(
                404,
                {
                    "error": "请求的页码不存在",
                    "page": page,
                    "page_count": page_count,
                },
            )
            return

        start = (page - 1) * PAGE_SIZE
        self._send_json(
            200,
            {
                "page": page,
                "page_count": page_count,
                "rows": [dict(row) for row in ORDERS[start : start + PAGE_SIZE]],
            },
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
    print(f"示例站已启动：http://{args.host}:{server.server_address[1]}/page-1.html")
    print(f"动态表格页面：http://{args.host}:{server.server_address[1]}/dynamic.html")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
