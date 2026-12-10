#!/usr/bin/env python3
"""用本地示例页面和真实 Chromium 验证会话收藏的完整 CLI 流程。"""

from __future__ import annotations

import functools
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "session_bookmarks"


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, _format: str, *args: object) -> None:
        pass


def cli_prefix() -> list[str]:
    return [sys.executable, "-m", "browser_pilot.cli"]


def run_cli(prefix: list[str], args: list[str], env: dict[str, str]) -> str:
    result = subprocess.run(
        prefix + args,
        check=False,
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    output = result.stdout + result.stderr
    if result.returncode:
        raise RuntimeError(
            f"browser-pilot {' '.join(args)} 退出码为 {result.returncode}：\n{output}"
        )
    print(output, end="")
    return output


def bookmark_id(output: str) -> str:
    match = re.search(r"书签编号：([^\s]+)", output)
    if not match:
        raise RuntimeError(f"命令输出没有书签编号：\n{output}")
    return match.group(1)


def main() -> int:
    prefix = cli_prefix()
    with tempfile.TemporaryDirectory(prefix="session-bookmarks-", dir=ROOT) as temp_dir:
        work = Path(temp_dir)
        tmpdir = work / "tmp"
        tmpdir.mkdir()
        env = os.environ.copy()
        env["TMPDIR"] = str(tmpdir)
        profile = work / "chromium-profile"

        handler = functools.partial(QuietHandler, directory=str(EXAMPLE))
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base_url = f"http://127.0.0.1:{server.server_port}"
            urls = [f"{base_url}/page-one.html", f"{base_url}/page-two.html"]
            for url in urls:
                for _ in range(50):
                    try:
                        with urlopen(url, timeout=1) as response:
                            if response.status == 200:
                                break
                    except OSError:
                        time.sleep(0.1)
                else:
                    raise RuntimeError(f"本地示例页面无法访问：{url}")

            saved_ids = []
            notes = ["第一处重要页面", "稍后继续阅读"]
            for url, note in zip(urls, notes):
                output = run_cli(
                    prefix,
                    [
                        "bookmark", "save", "--url", url, "--note", note,
                        "--profile", str(profile), "--headless",
                    ],
                    env,
                )
                saved_ids.append(bookmark_id(output))

            listing = run_cli(
                prefix, ["bookmark", "list", "--profile", str(profile)], env
            )
            for url, note, bookmark in zip(urls, notes, saved_ids):
                if url not in listing or note not in listing or bookmark not in listing:
                    raise RuntimeError(f"收藏列表缺少页面、备注或编号：\n{listing}")

            selected_line = next(
                (line for line in listing.splitlines() if urls[1] in line), None
            )
            selected_id = re.search(r"书签编号：([^\s]+)", selected_line or "")
            if not selected_id or selected_id.group(1) != saved_ids[1]:
                raise RuntimeError(f"无法从收藏列表选择第二页：\n{listing}")

            reopened = run_cli(
                prefix,
                [
                    "bookmark", "open", selected_id.group(1),
                    "--profile", str(profile), "--headless",
                ],
                env,
            )
            expected_title = "会话收藏示例页二"
            if urls[1] not in reopened or expected_title not in reopened:
                raise RuntimeError(f"重新打开未到达目标页面：\n{reopened}")

            print("会话收藏冒烟验证完成：已收藏两个本地页面、列出备注并重新打开第二页。")
        finally:
            server.shutdown()
            thread.join(timeout=5)
            server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
