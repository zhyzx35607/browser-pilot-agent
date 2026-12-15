#!/usr/bin/env python3
"""Run the real-browser recipe replay and extraction recovery smokes."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def run(label: str, command: list[str], environment: dict[str, str]) -> None:
    print(f"\n== {label} ==", flush=True)
    result = subprocess.run(command, cwd=ROOT, env=environment, check=False)
    if result.returncode:
        raise SystemExit(result.returncode)


def main() -> int:
    temporary_root = Path(os.environ.get("TMPDIR", tempfile.gettempdir())).resolve()
    if not temporary_root.is_dir() or not os.access(temporary_root, os.W_OK):
        raise SystemExit(f"TMPDIR 必须是已存在且可写的目录：{temporary_root}")

    environment = os.environ.copy()
    environment["TMPDIR"] = str(temporary_root)
    environment["UV_PROJECT_ENVIRONMENT"] = str(temporary_root / "venv")
    environment["UV_CACHE_DIR"] = str(temporary_root / "uv-cache")
    environment.setdefault(
        "PLAYWRIGHT_BROWSERS_PATH",
        str(Path.home() / ".cache" / "ms-playwright"),
    )

    run(
        "同步项目依赖",
        ["uv", "sync", "--extra", "dev", "--project", str(ROOT)],
        environment,
    )
    run(
        "真实 CLI 配方回放",
        [
            "uv",
            "run",
            "--offline",
            "--no-sync",
            "--project",
            str(ROOT),
            "python",
            str(ROOT / "scripts" / "smoke_recipe_replay.py"),
        ],
        environment,
    )
    run(
        "真实 CLI 浏览器提取恢复",
        ["bash", str(ROOT / "scripts" / "smoke_extract_recovery.sh")],
        environment,
    )
    print("配方回放与浏览器提取恢复烟测全部通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
