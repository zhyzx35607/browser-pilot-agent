"""Write shareable HTML and Markdown reports for page watch checks."""

from __future__ import annotations

import base64
from difflib import SequenceMatcher
from html import escape
from pathlib import Path
import re

_CJK_CHARACTERS = "[\\u3400-\\u4dbf\\u4e00-\\u9fff\\uf900-\\ufaff\\u3040-\\u30ff\\u31f0-\\u31ff\\uac00-\\ud7af]"
_DIFF_TOKENS = re.compile(
    rf"{_CJK_CHARACTERS}|(?:(?!{_CJK_CHARACTERS})\S)+|\s+"
)


def write_watch_report(
    path: str | Path,
    *,
    name: str,
    url: str,
    selector: str,
    status: str,
    baseline_text: str | None,
    current_text: str | None,
    baseline_captured_at: str,
    current_captured_at: str,
    error: str | None = None,
    before_screenshot: str | Path | None = None,
    after_screenshot: str | Path | None = None,
    markdown_path: str | Path | None = None,
) -> Path:
    """Write an HTML report and a sibling Markdown report, returning the HTML path."""
    report_path = Path(path).expanduser().resolve()
    markdown_report_path = (
        Path(markdown_path).expanduser().resolve()
        if markdown_path is not None
        else report_path.with_suffix(".md")
    )
    if markdown_path is None and report_path.suffix.lower() == ".md":
        markdown_report_path = report_path
        report_path = report_path.with_suffix(".html")
    if markdown_report_path == report_path:
        raise ValueError("HTML and Markdown report paths must be different")
    report_path.parent.mkdir(parents=True, exist_ok=True)
    changes = compare_text(baseline_text, current_text)
    status_label = _status_label(status)

    def content_section(
        title: str, text: str | None, captured_at: str, screenshot: str | Path | None
    ) -> str:
        content = escape(text) if text is not None else "未能采集页面内容。"
        image = ""
        if screenshot is not None:
            image_path = Path(screenshot).expanduser()
            encoded = base64.b64encode(image_path.read_bytes()).decode("ascii")
            image = (
                f'<img class="capture" src="data:image/png;base64,{encoded}" '
                f'alt="{escape(title, quote=True)}截图">'
            )
        return (
            f"<section><h2>{escape(title)}</h2>"
            f"<p class=\"time\">采集时间：{escape(captured_at)}</p>"
            f"<pre>{content}</pre>{image}</section>"
        )

    def diff_section(title: str, values: list[str]) -> str:
        if not values:
            return f"<section><h3>{title}</h3><p>无</p></section>"
        items = "".join(f"<li><pre>{escape(value)}</pre></li>" for value in values)
        return f"<section><h3>{title}</h3><ul>{items}</ul></section>"

    changed_html = "".join(
        "<li><p>原文</p><pre>"
        + escape(before)
        + "</pre><p>新文</p><pre>"
        + escape(after)
        + "</pre></li>"
        for before, after in changes["changed"]
    )
    changed_html = (
        f"<section><h3>变化</h3><ul>{changed_html}</ul></section>"
        if changed_html
        else "<section><h3>变化</h3><p>无</p></section>"
    )
    error_section = (
        f'<p class="error">{escape(error)}</p>' if error is not None else ""
    )
    diff_html = (
        "<p>未能比较文字，因为本次页面内容未采集成功。</p>"
        if current_text is None
        else "".join(
            (
                diff_section("新增", changes["added"]),
                diff_section("删除", changes["deleted"]),
                changed_html,
            )
        )
    )
    document = f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>网页检查报告：{escape(name)}</title>
  <style>
    :root {{ color-scheme: light; font: 16px/1.55 system-ui, sans-serif; color: #172335; background: #f3f5f8; }}
    body {{ max-width: 960px; margin: 0 auto; padding: 28px; }}
    main {{ background: white; border: 1px solid #dbe2ea; border-radius: 12px; padding: 24px; }}
    h1 {{ margin: 0 0 8px; }} h2 {{ margin-bottom: 4px; }} h3 {{ margin-bottom: 6px; }}
    .status {{ display: inline-block; padding: 3px 10px; border-radius: 999px; background: #e7edf5; font-weight: 700; }}
    .details, .time {{ color: #536176; overflow-wrap: anywhere; }}
    pre {{ white-space: pre-wrap; overflow-wrap: anywhere; padding: 14px; background: #f5f7fa; border-radius: 8px; margin: 6px 0 12px; }}
    section {{ margin-top: 22px; }} li {{ margin: 10px 0; }}
    .error {{ color: #a32121; }} .capture {{ display: block; max-width: 100%; height: auto; border: 1px solid #dbe2ea; }}
    @media (max-width: 700px) {{ body {{ padding: 14px; }} main {{ padding: 16px; }} }}
  </style>
</head>
<body><main>
  <h1>网页检查报告：{escape(name)}</h1>
  <p class="status">{escape(status_label)}</p>
  <p class="details">页面地址：{escape(url)}<br>选择器：{escape(selector)}<br>本次检查时间：{escape(current_captured_at)}<br>对比基准时间：{escape(baseline_captured_at)}</p>
  {error_section}
  <section><h2>文字差异</h2>{diff_html}</section>
  {content_section("检查前基准", baseline_text, baseline_captured_at, before_screenshot)}
  {content_section("本次页面", current_text, current_captured_at, after_screenshot)}
</main></body>
</html>
"""
    report_path.write_text(document, encoding="utf-8")
    markdown_report_path.parent.mkdir(parents=True, exist_ok=True)
    _write_markdown_report(
        markdown_report_path,
        name=name,
        url=url,
        selector=selector,
        status=status,
        baseline_text=baseline_text,
        current_text=current_text,
        baseline_captured_at=baseline_captured_at,
        current_captured_at=current_captured_at,
        changes=changes,
        error=error,
    )
    return report_path


def compare_text(
    baseline_text: str | None, current_text: str | None
) -> dict[str, list[str] | list[tuple[str, str]]]:
    """Return inserted, deleted, and replaced text chunks in reading order."""
    added: list[str] = []
    deleted: list[str] = []
    changed: list[tuple[str, str]] = []
    if baseline_text is None or current_text is None:
        return {"added": added, "deleted": deleted, "changed": changed}

    before_words = _DIFF_TOKENS.findall(baseline_text)
    after_words = _DIFF_TOKENS.findall(current_text)
    matcher = SequenceMatcher(a=before_words, b=after_words, autojunk=False)
    for (
        operation,
        before_start,
        before_end,
        after_start,
        after_end,
    ) in matcher.get_opcodes():
        before = "".join(before_words[before_start:before_end])
        after = "".join(after_words[after_start:after_end])
        if operation == "insert":
            if after.strip():
                added.append(after.strip())
        elif operation == "delete":
            if before.strip():
                deleted.append(before.strip())
        elif operation == "replace":
            before_chunk = before_words[before_start:before_end]
            after_chunk = after_words[after_start:after_end]
            if len(before_chunk) == len(after_chunk):
                changed.append((before, after))
            else:
                paired_count = min(len(before_chunk), len(after_chunk))
                if paired_count:
                    changed.append(
                        (
                            "".join(before_chunk[:paired_count]),
                            "".join(after_chunk[:paired_count]),
                        )
                    )
                if len(before_chunk) > paired_count:
                    deleted_text = "".join(before_chunk[paired_count:]).strip()
                    if deleted_text:
                        deleted.append(deleted_text)
                if len(after_chunk) > paired_count:
                    added_text = "".join(after_chunk[paired_count:]).strip()
                    if added_text:
                        added.append(added_text)
    return {"added": added, "deleted": deleted, "changed": changed}


def _write_markdown_report(
    path: Path,
    *,
    name: str,
    url: str,
    selector: str,
    status: str,
    baseline_text: str | None,
    current_text: str | None,
    baseline_captured_at: str,
    current_captured_at: str,
    changes: dict[str, list[str] | list[tuple[str, str]]],
    error: str | None,
) -> None:
    lines = [
        f"# 网页检查报告：{_markdown_escape(name)}",
        "",
        f"- 检查结果：{_markdown_escape(_status_label(status))}",
        f"- 页面地址：{_inline_code(url)}",
        f"- CSS 选择器：{_inline_code(selector)}",
        f"- 本次检查时间：{current_captured_at}",
        f"- 对比基准时间：{baseline_captured_at}",
        "",
        "## 文字差异",
        "",
    ]
    if error is not None:
        lines.extend((f"采集错误：{error}", ""))
    if current_text is None:
        lines.extend(("本次页面内容未能采集，无法比较文字。", ""))
    else:
        _append_text_changes(lines, "新增", changes["added"])
        _append_text_changes(lines, "删除", changes["deleted"])
        lines.extend(("### 变化", ""))
        changed = changes["changed"]
        if changed:
            for before, after in changed:
                lines.extend(
                    (
                        "原文：",
                        "",
                        _code_block(before),
                        "",
                        "新文：",
                        "",
                        _code_block(after),
                        "",
                    )
                )
        else:
            lines.extend(("无", ""))
    lines.extend(
        (
            "## 检查前基准",
            "",
            f"采集时间：{baseline_captured_at}",
            "",
            _code_block(baseline_text or "未能采集页面内容。"),
            "",
            "## 本次页面",
            "",
            f"采集时间：{current_captured_at}",
            "",
            _code_block(current_text or "未能采集页面内容。"),
            "",
        )
    )
    path.write_text("\n".join(lines), encoding="utf-8")


def _append_text_changes(
    lines: list[str], title: str, values: list[str] | list[tuple[str, str]]
) -> None:
    lines.extend((f"### {title}", ""))
    if values:
        for value in values:
            lines.extend((_code_block(str(value)), ""))
    else:
        lines.append("无")
    lines.append("")


def _code_block(text: str) -> str:
    longest_backtick_run = max(
        (len(run) for run in re.findall(r"`+", text)), default=0
    )
    fence = "`" * max(3, longest_backtick_run + 1)
    return f"{fence}\n{text}\n{fence}"


def _inline_code(text: str) -> str:
    longest_backtick_run = max(
        (len(run) for run in re.findall(r"`+", text)), default=0
    )
    fence = "`" * (longest_backtick_run + 1)
    return f"{fence}{text}{fence}"


def _markdown_escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace("[", "\\[")
        .replace("]", "\\]")
        .replace("#", "\\#")
    )


def _status_label(status: str) -> str:
    return {
        "changed": "发现变化",
        "unchanged": "没有变化",
        "missing element": "未找到目标内容",
        "page-load failure": "页面加载失败",
    }.get(status, status)
