#!/usr/bin/env python3
"""依次运行真实浏览器文章提取与分页 CSV 恢复烟测。

此兼容入口复用现有文章提取和分页烟测，通过一个命令检查两种浏览器工作流。
"""

from __future__ import annotations

import os
from pathlib import Path

try:
    from scripts.smoke_extract_ci_recovery import (
        REDACTED_VALUES,
        main as extract_main,
        resolve_cli,
        sanitize_log_text,
    )
    from scripts.smoke_paginated_table_csv import main as paginated_csv_main
except ModuleNotFoundError:
    # ``python scripts/smoke_browser_extract_ci_recovery.py`` puts the scripts
    # directory on ``sys.path`` instead of the repository root.
    from smoke_extract_ci_recovery import (
        REDACTED_VALUES,
        main as extract_main,
        resolve_cli,
        sanitize_log_text,
    )
    from smoke_paginated_table_csv import main as paginated_csv_main


def main() -> int:
    exit_code = extract_main()
    if exit_code:
        return exit_code
    # The pagination smoke invokes the installed CLI by name.  Reuse extraction's
    # executable lookup even when this script's Python is outside that environment.
    original_path = os.environ.get("PATH")
    cli_directory = str(Path(resolve_cli()[0]).parent)
    os.environ["PATH"] = os.pathsep.join(
        (cli_directory, original_path) if original_path else (cli_directory,)
    )
    try:
        return paginated_csv_main()
    finally:
        if original_path is None:
            os.environ.pop("PATH", None)
        else:
            os.environ["PATH"] = original_path


if __name__ == "__main__":
    try:
        exit_code = main()
    except Exception as exc:
        safe_message = sanitize_log_text(str(exc), REDACTED_VALUES)
        raise SystemExit(f"烟测失败：{safe_message}") from None
    raise SystemExit(exit_code)
