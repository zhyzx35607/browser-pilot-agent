"""Write shareable HTML and Markdown reports for page watch checks."""

from __future__ import annotations

import base64
from difflib import SequenceMatcher
from html import escape
from pathlib import Path
import re

_SENTENCE_BOUNDARIES = re.compile(r"(?<=[.!?])\s+|(?<=[。！？])")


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


def write_text_comparison_report(
    path: str | Path,
    *,
    before_url: str,
    after_url: str,
    selector: str,
    before_status: str,
    after_status: str,
    before_text: str | None,
    after_text: str | None,
    before_captured_at: str,
    after_captured_at: str,
    before_error: str | None = None,
    after_error: str | None = None,
    markdown_path: str | Path | None = None,
) -> Path:
    """Write an HTML and Markdown comparison report for two page captures."""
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
    markdown_report_path.parent.mkdir(parents=True, exist_ok=True)

    changes = compare_text(before_text, after_text)
    captured = before_status == "ok" and after_status == "ok"
    capture_status_labels = {
        "ok": "采集成功",
        "missing": "未找到目标内容",
        "load-failed": "网页加载失败",
    }
    if not captured:
        status = "采集未完成，无法完整比较"
    elif any(changes.values()):
        status = "发现文字变化"
    else:
        status = "没有文字变化"

    def capture_section(
        title: str,
        url: str,
        capture_status: str,
        text: str | None,
        captured_at: str,
        error: str | None,
    ) -> str:
        content = escape(text) if text is not None else "未能采集页面内容。"
        error_html = (
            f'<p class="error">错误：{escape(error)}</p>' if error else ""
        )
        return (
            f"<section><h2>{escape(title)}</h2>"
            f'<p class="details">页面地址：{escape(url)}<br>'
            f"采集状态：{escape(capture_status_labels.get(capture_status, capture_status))}<br>"
            f"采集时间：{escape(captured_at)}</p>"
            f"{error_html}<pre>{content}</pre></section>"
        )

    def diff_section(title: str, values: list[str]) -> str:
        if not values:
            return f"<section><h3>{title}</h3><p>无</p></section>"
        items = "".join(f"<li><pre>{escape(value)}</pre></li>" for value in values)
        return f"<section><h3>{title}</h3><ul>{items}</ul></section>"

    if captured:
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
        diff_html = "".join(
            (
                diff_section("新增", changes["added"]),
                diff_section("删除", changes["deleted"]),
                changed_html,
            )
        )
    else:
        diff_html = "<p>至少一个页面未能采集，无法比较文字。</p>"

    document = f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>网页文字对比报告</title>
  <style>
    :root {{ color-scheme: light; font: 16px/1.55 system-ui, sans-serif; color: #172335; background: #f3f5f8; }}
    body {{ max-width: 960px; margin: 0 auto; padding: 28px; }}
    main {{ background: white; border: 1px solid #dbe2ea; border-radius: 12px; padding: 24px; }}
    h1 {{ margin: 0 0 8px; }} h2 {{ margin-bottom: 4px; }} h3 {{ margin-bottom: 6px; }}
    .status {{ display: inline-block; padding: 3px 10px; border-radius: 999px; background: #e7edf5; font-weight: 700; }}
    .details {{ color: #536176; overflow-wrap: anywhere; }}
    pre {{ white-space: pre-wrap; overflow-wrap: anywhere; padding: 14px; background: #f5f7fa; border-radius: 8px; margin: 6px 0 12px; }}
    section {{ margin-top: 22px; }} li {{ margin: 10px 0; }} .error {{ color: #a32121; }}
    @media (max-width: 700px) {{ body {{ padding: 14px; }} main {{ padding: 16px; }} }}
  </style>
</head>
<body><main>
  <h1>网页文字对比报告</h1>
  <p class="status">{escape(status)}</p>
  <p class="details">前一版本：{escape(before_url)}<br>后一版本：{escape(after_url)}<br>选择器：{escape(selector)}</p>
  <section><h2>文字差异</h2>{diff_html}</section>
  {capture_section("前一版本页面", before_url, before_status, before_text, before_captured_at, before_error)}
  {capture_section("后一版本页面", after_url, after_status, after_text, after_captured_at, after_error)}
</main></body>
</html>
"""
    report_path.write_text(document, encoding="utf-8")

    lines = [
        "# 网页文字对比报告",
        "",
        f"- 对比结果：{status}",
        f"- 前一版本：{_inline_code(before_url)}",
        f"- 后一版本：{_inline_code(after_url)}",
        f"- CSS 选择器：{_inline_code(selector)}",
        "",
        "## 文字差异",
        "",
    ]
    if captured:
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
    else:
        lines.extend(("至少一个页面未能采集，无法比较文字。", ""))

    for title, url, capture_status, text, captured_at, error in (
        (
            "前一版本页面",
            before_url,
            before_status,
            before_text,
            before_captured_at,
            before_error,
        ),
        (
            "后一版本页面",
            after_url,
            after_status,
            after_text,
            after_captured_at,
            after_error,
        ),
    ):
        lines.extend(
            (
                f"## {title}",
                "",
                f"页面地址：{_inline_code(url)}",
                f"采集状态：{capture_status_labels.get(capture_status, capture_status)}",
                f"采集时间：{captured_at}",
            )
        )
        if error:
            lines.append(f"错误：{error}")
        lines.extend(("", _code_block(text or "未能采集页面内容。"), ""))
    markdown_report_path.write_text("\n".join(lines), encoding="utf-8")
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

    if " ".join(baseline_text.split()) == " ".join(current_text.split()):
        return {"added": added, "deleted": deleted, "changed": changed}

    if "\n" in baseline_text or "\n" in current_text:
        before_lines = [" ".join(line.split()) for line in baseline_text.splitlines()]
        after_lines = [" ".join(line.split()) for line in current_text.splitlines()]
        matcher = SequenceMatcher(a=before_lines, b=after_lines, autojunk=False)
        for operation, before_start, before_end, after_start, after_end in matcher.get_opcodes():
            before_chunk = before_lines[before_start:before_end]
            after_chunk = after_lines[after_start:after_end]
            if operation == "insert":
                added.extend(line for line in after_chunk if line)
            elif operation == "delete":
                deleted.extend(line for line in before_chunk if line)
            elif operation == "replace":
                paired_count = min(len(before_chunk), len(after_chunk))
                for index in range(paired_count):
                    before_line = before_chunk[index]
                    after_line = after_chunk[index]
                    if not before_line:
                        if after_line:
                            added.append(after_line)
                    elif not after_line:
                        deleted.append(before_line)
                    elif SequenceMatcher(
                        a=before_line, b=after_line, autojunk=False
                    ).ratio() >= 0.65:
                        changed.append((before_line, after_line))
                    else:
                        deleted.append(before_line)
                        added.append(after_line)
                deleted.extend(line for line in before_chunk[paired_count:] if line)
                added.extend(line for line in after_chunk[paired_count:] if line)
        return {"added": added, "deleted": deleted, "changed": changed}

    before_sentences = [
        sentence.strip()
        for sentence in _SENTENCE_BOUNDARIES.split(baseline_text)
        if sentence.strip()
    ]
    after_sentences = [
        sentence.strip()
        for sentence in _SENTENCE_BOUNDARIES.split(current_text)
        if sentence.strip()
    ]
    matcher = SequenceMatcher(a=before_sentences, b=after_sentences, autojunk=False)
    for (
        operation,
        before_start,
        before_end,
        after_start,
        after_end,
    ) in matcher.get_opcodes():
        before_chunk = before_sentences[before_start:before_end]
        after_chunk = after_sentences[after_start:after_end]
        if operation == "insert":
            added.extend(after_chunk)
        elif operation == "delete":
            deleted.extend(before_chunk)
        elif operation == "replace":
            paired_count = min(len(before_chunk), len(after_chunk))
            for index in range(paired_count):
                before_sentence = before_chunk[index]
                after_sentence = after_chunk[index]
                if SequenceMatcher(
                    a=before_sentence, b=after_sentence, autojunk=False
                ).ratio() >= 0.65:
                    changed.append((before_sentence, after_sentence))
                else:
                    deleted.append(before_sentence)
                    added.append(after_sentence)
            deleted.extend(before_chunk[paired_count:])
            added.extend(after_chunk[paired_count:])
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
