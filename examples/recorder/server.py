"""启动用于试用 Browser Pilot 配方录制的本地表单。"""

from __future__ import annotations

import argparse
import html
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs


PAGE = """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Browser Pilot 配方录制示例</title>
  <style>
    body { font: 16px/1.5 system-ui, sans-serif; margin: 3rem auto; max-width: 42rem; padding: 0 1rem; }
    label { display: block; margin: 1rem 0; }
    input, select, textarea { box-sizing: border-box; display: block; margin-top: .3rem; padding: .5rem; width: 100%; }
    button { padding: .6rem 1rem; }
  </style>
</head>
<body>
  <main>
    <h1>项目申请</h1>
    <form action="/submit" method="post">
      <label>姓名 <input name="name" autocomplete="name" required></label>
      <label>邮箱 <input name="email" type="email" autocomplete="email" required></label>
      <label>类别
        <select name="category" required>
          <option value="">请选择类别</option>
          <option value="research">研究</option>
          <option value="support">支持</option>
        </select>
      </label>
      <label>详情 <textarea name="details" rows="4" required></textarea></label>
      <button type="submit">提交申请</button>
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
                "<!doctype html><html lang='zh-CN'><meta charset='utf-8'>"
                "<title>申请已收到</title><main>"
                "<h1 id='confirmation'>申请已收到</h1>"
                f"<p>类别：<span id='submitted-category'>{category}</span></p>"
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
    parser = argparse.ArgumentParser(description="启动 Browser Pilot 配方录制示例表单站点")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（默认：127.0.0.1）")
    parser.add_argument("--port", type=int, default=8765, help="端口（默认：8765，使用 0 可自动分配）")
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("results/recorder-fixture/submission.json"),
        help="表单字段的保存路径",
    )
    args = parser.parse_args()
    receipt_path = args.out.resolve()
    server = ThreadingHTTPServer((args.host, args.port), make_handler(receipt_path))
    print(f"示例站已启动：http://{args.host}:{server.server_port}/")
    print(f"表单字段将保存到：{receipt_path}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("正在停止示例站")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
