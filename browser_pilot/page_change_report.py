"""Capture before-and-after page state for a browser recipe run."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from typing import Any

_TEXT_LIMIT = 5_000


class PageChangeReport:
    """Collect page snapshots and write a JSON and Markdown report."""

    def __init__(self, output_dir: str | Path) -> None:
        self.output_dir = Path(output_dir).expanduser().resolve()
        self.before: dict[str, Any] | None = None
        self.after: dict[str, Any] | None = None
        self.json_path = self.output_dir / "report.json"
        self.markdown_path = self.output_dir / "report.md"

    def capture_before(self, page: Any) -> None:
        if self.before is None:
            self.before = self._capture(page, "before.png")

    def finish(
        self, page: Any | None, *, status: str, error: str | None = None
    ) -> list[Path]:
        if page is not None:
            self.after = self._capture(page, "after.png")
        report = {
            "status": status,
            "error": error,
            "before": self.before,
            "after": self.after,
        }
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.json_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        self.markdown_path.write_text(
            self._markdown(report), encoding="utf-8"
        )
        return [
            path
            for path in (
                self.before and self._screenshot_path(self.before),
                self.after and self._screenshot_path(self.after),
                self.json_path,
                self.markdown_path,
            )
            if path is not None and path.is_file()
        ]

    def _capture(self, page: Any, screenshot_name: str) -> dict[str, Any]:
        state: dict[str, Any] = {
            "captured_at": datetime.now(timezone.utc).isoformat(),
            "url": None,
            "title": None,
            "text_summary": None,
            "screenshot": None,
            "errors": [],
        }
        errors: list[str] = state["errors"]
        try:
            state["url"] = page.url
        except Exception as exc:
            errors.append(f"url: {exc}")
        try:
            state["title"] = page.title()
        except Exception as exc:
            errors.append(f"title: {exc}")
        try:
            text = page.evaluate("() => document.body.innerText")
            if not isinstance(text, str):
                text = str(text or "")
            if len(text) > _TEXT_LIMIT:
                text = f"{text[:_TEXT_LIMIT]}… [截断，原文超过 {_TEXT_LIMIT} 个字符]"
            state["text_summary"] = text
        except Exception as exc:
            errors.append(f"text_summary: {exc}")
        try:
            self.output_dir.mkdir(parents=True, exist_ok=True)
            screenshot_path = self.output_dir / screenshot_name
            page.screenshot(path=str(screenshot_path), full_page=True)
            state["screenshot"] = screenshot_name
        except Exception as exc:
            errors.append(f"screenshot: {exc}")
        return state

    def _screenshot_path(self, state: dict[str, Any]) -> Path | None:
        screenshot = state.get("screenshot")
        return self.output_dir / screenshot if isinstance(screenshot, str) else None

    @staticmethod
    def _markdown(report: dict[str, Any]) -> str:
        status = {"success": "成功", "failed": "失败"}.get(
            str(report["status"]), str(report["status"])
        )
        lines = [
            "# 页面变化报告",
            "",
            f"- 状态：{status}",
        ]
        if report.get("error"):
            lines.extend([f"- 错误：{report['error']}"])
        for key, label in (("before", "执行前"), ("after", "执行后")):
            state = report.get(key)
            lines.extend(["", f"## {label}", ""])
            if not isinstance(state, dict):
                lines.append("无法获取页面状态。")
                continue
            lines.extend(
                [
                    f"- 采集时间：{state.get('captured_at') or ''}",
                    f"- 页面 URL：{state.get('url') or ''}",
                    f"- 页面标题：{state.get('title') or ''}",
                ]
            )
            screenshot = state.get("screenshot")
            if screenshot:
                lines.append(f"- 截图：`{screenshot}`")
            text = state.get("text_summary")
            lines.extend(["", "### 页面可见文本摘要", ""])
            if text is None:
                lines.append("无法获取页面文本。")
            else:
                lines.append(f"<pre>{escape(text)}</pre>")
            errors = state.get("errors")
            if errors:
                lines.extend(["", "采集错误：" + "；".join(errors)])
        return "\n".join(lines) + "\n"
