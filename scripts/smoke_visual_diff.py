#!/usr/bin/env python3
"""Exercise URL-to-URL visual comparison with a local Chromium capture."""

from __future__ import annotations

import shlex
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


class PageHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path not in ("/before", "/after"):
            self.send_error(404)
            return

        changed = self.path == "/after"
        title = "改版后的价格面板" if changed else "价格面板"
        color = "#cf4b18" if changed else "#2463eb"
        version = "第二版" if changed else "第一版"
        body = f"""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><title>{title}</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; color: #202938; font: 18px/1.5 sans-serif; background: #f4f6f9; }}
  header {{ height: 88px; padding: 24px 40px; background: white; border-bottom: 1px solid #d9dee7; }}
  main {{ width: 760px; margin: 32px auto; }}
  .changed-area {{ height: 200px; padding: 24px 28px; color: white; background: {color}; }}
  .changed-area p {{ margin-top: 12px; }}
  .details {{ height: 230px; margin-top: 24px; padding: 24px 28px; background: white; }}
</style>
<header>本地商品目录</header>
<main><section class="changed-area"><strong>{title}</strong>
  <p>页面版本：{version}</p>
</section><section class="details"><h2>商品说明</h2><p>此区域保持不变，用于确认差异只来自真实改版内容。</p></section></main>
</html>""".encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


def run_cli(*arguments: str) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-m", "browser_pilot.cli", *arguments]
    print(f"$ (cd {shlex.quote(str(ROOT))} && {shlex.join(command)})")
    result = subprocess.run(
        command,
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    if result.returncode:
        raise RuntimeError(
            f"CLI 执行失败，退出码 {result.returncode}\n"
            f"标准输出：\n{result.stdout}\n标准错误：\n{result.stderr}"
        )
    if result.stdout:
        print(result.stdout, end="")
    return result


def verify_png(path: Path) -> tuple[int, int]:
    if not path.is_file() or path.stat().st_size == 0:
        raise RuntimeError(f"缺少非空 PNG 产物：{path}")
    with Image.open(path) as image:
        if image.format != "PNG" or image.width <= 0 or image.height <= 0:
            raise RuntimeError(
                f"PNG 产物无效：{path}，格式 {image.format}，尺寸 {image.size}"
            )
        dimensions = image.size
        image.verify()
    return dimensions


def main() -> int:
    output = Path(tempfile.mkdtemp(prefix="browser-pilot-visual-diff-smoke-")).resolve()
    before_path = output / "before.png"
    after_path = output / "after.png"
    diff_path = output / "diff.png"
    side_by_side_path = output / "side-by-side.png"

    server = ThreadingHTTPServer(("127.0.0.1", 0), PageHandler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        base_url = f"http://127.0.0.1:{server.server_address[1]}"
        before_url = f"{base_url}/before"
        after_url = f"{base_url}/after"
        with tempfile.TemporaryDirectory(prefix="browser-pilot-visual-diff-profile-") as profile_root:
            profile = Path(profile_root) / "chromium-profile"
            run_cli(
                "screenshot-compare",
                "urls",
                before_url,
                after_url,
                "--out",
                str(output),
                "--profile",
                str(profile),
                "--viewport",
                "1280x800",
            )

        before_size = verify_png(before_path)
        after_size = verify_png(after_path)
        diff_size = verify_png(diff_path)
        side_by_side_size = verify_png(side_by_side_path)
        if before_size != after_size or diff_size != before_size:
            raise RuntimeError(
                f"前后截图或差异图尺寸不一致：{before_size}, {after_size}, {diff_size}"
            )
        expected_pair_size = (before_size[0] * 2 + 24, before_size[1] + 46)
        if side_by_side_size != expected_pair_size:
            raise RuntimeError(
                f"并排 PNG 尺寸异常：预期 {expected_pair_size}，实际 {side_by_side_size}"
            )
        with Image.open(diff_path) as diff_image:
            if diff_image.convert("RGB").getpixel((640, 220)) != (255, 0, 0):
                raise RuntimeError("差异 PNG 没有在已知改版区域标记红色差异")

        print(f"视觉差异烟测通过，PNG 产物目录：{output}")
        return 0
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
