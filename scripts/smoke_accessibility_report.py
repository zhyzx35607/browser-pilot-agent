#!/usr/bin/env python3
"""运行本地示例页并验证可访问性报告的实际 CLI 输出。"""

from __future__ import annotations

import runpy
from pathlib import Path


if __name__ == "__main__":
    runpy.run_path(
        str(Path(__file__).with_name("smoke_accessibility_review.py")),
        run_name="__main__",
    )
