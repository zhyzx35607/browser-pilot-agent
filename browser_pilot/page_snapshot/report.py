"""Write the Markdown report for a page snapshot."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any
from urllib.parse import quote


def write_page_snapshot_report(
    path: str | Path,
    *,
    output_path: str | Path,
    title: str,
    final_url: str,
    status: str,
    http_status: int | None,
    load_result: str,
    screenshot_error: str = "",
) -> Path:
    """Write a self-contained Markdown summary with a relative image link."""
    report_path = Path(path).expanduser().resolve()
    screenshot_path = Path(output_path).expanduser().resolve()
    report_path.parent.mkdir(parents=True, exist_ok=True)

    try:
        relative_screenshot = screenshot_path.relative_to(report_path.parent)
    except ValueError:
        relative_screenshot = Path(os.path.relpath(screenshot_path, report_path.parent))
    screenshot_link = quote(relative_screenshot.as_posix(), safe="/._-")
    screenshot_line = (
        f"- 截图：[PNG]({screenshot_link})"
        if screenshot_path.is_file()
        else "- 截图：未生成"
    )
    status_label = {
        "success": "成功",
        "http_error": "HTTP 错误",
        "timeout": "超时",
        "navigation_error": "导航失败",
        "capture_error": "截图失败",
    }.get(status, status)
    status_line = (
        f"{status_label}（HTTP {http_status}）"
        if http_status is not None
        else status_label
    )
    lines = [
        "# 网页快照",
        "",
        f"- 标题：{_markdown_text(title)}",
        f"- 最终网址：{_markdown_text(final_url)}",
        f"- 状态：{_markdown_text(status_line)}",
        f"- 加载结果：{_markdown_text(load_result)}",
        screenshot_line,
    ]
    if screenshot_error:
        lines.append(f"- 截图错误：{_markdown_text(screenshot_error)}")
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return report_path


def _markdown_text(value: Any) -> str:
    text = " ".join(str(value).split())
    for character in ("\\", "`", "*", "_", "[", "]", "|", "<", ">"):
        text = text.replace(character, f"\\{character}")
    return text
