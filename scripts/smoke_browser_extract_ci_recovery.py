#!/usr/bin/env python3
"""Run the real-browser article extraction CI recovery smoke.

This name is kept as a compatibility entry point for callers that describe the
smoke by its browser coverage.  The implementation lives in
``smoke_extract_ci_recovery`` so both entry points exercise exactly the same
fixture, Chromium checks, and CLI commands.
"""

from __future__ import annotations

try:
    from scripts.smoke_extract_ci_recovery import (
        REDACTED_VALUES,
        main,
        sanitize_log_text,
    )
except ModuleNotFoundError:
    # ``python scripts/smoke_browser_extract_ci_recovery.py`` puts the scripts
    # directory on ``sys.path`` instead of the repository root.
    from smoke_extract_ci_recovery import REDACTED_VALUES, main, sanitize_log_text


if __name__ == "__main__":
    try:
        exit_code = main()
    except Exception as exc:
        safe_message = sanitize_log_text(str(exc), REDACTED_VALUES)
        raise SystemExit(f"烟测失败：{safe_message}") from None
    raise SystemExit(exit_code)
