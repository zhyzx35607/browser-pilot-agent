#!/usr/bin/env python3
"""Serve the local accessibility fixture and verify a real CLI JSON export."""

from __future__ import annotations

import argparse
import json
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_DIR = ROOT / "examples" / "accessibility_review"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out", type=Path,
        default=Path("results/accessibility-review-smoke/report.json"),
        help="JSON 报告输出路径",
    )
    args = parser.parse_args()

    cli = shutil.which("browser-pilot")
    if cli:
        cli_prefix = [cli]
        cli_env = None
    else:
        # Keep the smoke usable from a checkout with project dependencies already
        # available, without asking uv to create or populate an environment.
        cli_prefix = [sys.executable, "-m", "browser_pilot.cli"]
        cli_env = None

    output = args.out.expanduser()
    if not output.is_absolute():
        output = ROOT / output
    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    server = subprocess.Popen(
        [
            sys.executable, "-m", "http.server", str(port),
            "--bind", "127.0.0.1", "--directory", str(FIXTURE_DIR),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        base_url = f"http://127.0.0.1:{port}"
        for _ in range(50):
            if server.poll() is not None:
                raise RuntimeError("本地示例网页服务在启动前退出")
            try:
                with urlopen(f"{base_url}/fixture.html", timeout=1) as response:
                    if response.status == 200:
                        break
            except OSError:
                time.sleep(0.1)
        else:
            raise RuntimeError("本地示例网页服务未能启动")

        with tempfile.TemporaryDirectory(
            prefix="accessibility-profile-", dir=output.parent
        ) as profile:
            command = cli_prefix + [
                "accessibility-review", f"{base_url}/fixture.html",
                "--severity", "all", "--out", str(output),
                "--profile", profile,
            ]
            result = subprocess.run(
                command, cwd=ROOT, check=True, text=True, env=cli_env,
            )

        if not output.is_file():
            raise RuntimeError(f"未生成 JSON 报告：{output}")
        report = json.loads(output.read_text(encoding="utf-8"))
        if not isinstance(report, dict) or not isinstance(report.get("issues"), list):
            raise RuntimeError("JSON 报告缺少 issues 列表")

        issue_ids = {issue.get("issue") for issue in report["issues"]}
        expected = {"missing-image-alt", "unnamed-control", "low-contrast"}
        missing = expected - issue_ids
        if missing:
            raise RuntimeError(f"示例问题未被检查到：{', '.join(sorted(missing))}")
        if not any(
            issue.get("issue") == "low-contrast"
            and issue.get("selector") == "#contrast-on-white"
            for issue in report["issues"]
        ):
            raise RuntimeError("嵌套背景中的低对比度文字未按最内层背景定位")
        if not all(issue.get("selector") or issue.get("element") for issue in report["issues"]):
            raise RuntimeError("至少一条问题缺少元素定位信息")
        print(f"可访问性检查烟测通过：共 {report.get('total', len(report['issues']))} 条，报告 {output}")
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
