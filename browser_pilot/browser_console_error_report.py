"""Capture browser console and network failures in a Markdown report."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Request, Response, sync_playwright

from .browser_session import open_browser_session, save_browser_session


_URL_RE = re.compile(r"(?i)\b(?:https?|wss?)://[^\s<>\"'`]+")
_QUERY_PARAMETER_RE = re.compile(r"([?&][^?&=\s#\"'<>]+)=([^&\s#\"'<>]*)")
_SENSITIVE_FIELD_RE = re.compile(
    r"(?i)(\b(?:proxy-authorization|authorization|set-cookie|cookie|"
    r"[a-z0-9_.-]*(?:api[-_]?key|access[-_]?key|token|secret|password|passwd|credential)"
    r"[a-z0-9_.-]*)\b\s*[:=]\s*)(?:\"[^\"]*\"|'[^']*'|[^\r\n]*)"
)
_SENSITIVE_HEADER_RE = re.compile(
    r"(?i)(?:authorization|cookie|api[-_]?key|access[-_]?key|token|secret|"
    r"password|passwd|credential)"
)


def run_browser_console_error_report(
    url: str,
    output: str | Path,
    *,
    timeout: int = 30_000,
    headed: bool = False,
    profile: str | Path | None = None,
) -> dict[str, Any]:
    """Visit one page and write its console, script, and network errors as Markdown."""
    target_url = url.strip()
    if not target_url:
        raise ValueError("请提供要检查的网页地址")
    if timeout < 1:
        raise ValueError("--timeout 必须大于 0")

    output_path = Path(output).expanduser().resolve()
    if output_path.suffix.casefold() != ".md":
        raise ValueError("输出路径必须使用 .md 扩展名")
    output_path.parent.mkdir(parents=True, exist_ok=True)

    findings: dict[str, list[dict[str, Any]]] = {
        "console": [],
        "pageerror": [],
        "http": [],
        "requestfailed": [],
    }

    with sync_playwright() as playwright:
        context = open_browser_session(playwright, headed=headed, profile=profile)
        page = context.pages[0] if context.pages else context.new_page()
        page.on("console", lambda message: _record_console(message, findings["console"]))
        page.on("pageerror", lambda error: findings["pageerror"].append({"error": _sanitize_text(str(error))}))
        page.on("response", lambda response: _record_response(response, findings["http"]))
        page.on(
            "requestfailed",
            lambda request: _record_request_failure(request, findings["requestfailed"]),
        )
        try:
            try:
                page.goto(target_url, wait_until="load", timeout=timeout)
            except PlaywrightError as exc:
                findings["pageerror"].append({"error": _sanitize_text(f"无法完成页面加载：{exc}")})
            page.wait_for_timeout(min(500, timeout))
            page_url = page.url or target_url
            title = _sanitize_text(page.title().strip())
        finally:
            try:
                save_browser_session(context, profile=profile)
            finally:
                context.close()

    report = _render_report(page_url, title, findings)
    output_path.write_text(report, encoding="utf-8")
    counts = {name: len(rows) for name, rows in findings.items()}
    return {
        "output": output_path,
        "report": output_path,
        "url": _sanitize_url(page_url),
        "title": title,
        "console_errors": findings["console"],
        "page_errors": findings["pageerror"],
        "counts": counts,
        "total": sum(counts.values()),
    }


def _record_console(message: Any, rows: list[dict[str, Any]]) -> None:
    if message.type != "error":
        return
    location = message.location or {}
    rows.append(
        {
            "message": _sanitize_text(message.text),
            "url": _sanitize_url(str(location.get("url", ""))),
            "line": location.get("lineNumber", ""),
            "column": location.get("columnNumber", ""),
        }
    )


def _record_response(response: Response, rows: list[dict[str, Any]]) -> None:
    if response.status < 400:
        return
    request = response.request
    rows.append(
        {
            "method": request.method,
            "url": _sanitize_url(response.url),
            "status": response.status,
            "status_text": _sanitize_text(response.status_text),
            "sensitive_headers": _sensitive_request_header_names(request),
        }
    )


def _record_request_failure(request: Request, rows: list[dict[str, Any]]) -> None:
    failure = request.failure or "请求失败（未提供原因）"
    rows.append(
        {
            "method": request.method,
            "url": _sanitize_url(request.url),
            "failure": _sanitize_text(failure),
            "sensitive_headers": _sensitive_request_header_names(request),
        }
    )


def _sensitive_request_header_names(request: Request) -> list[str]:
    return sorted(
        name
        for name in request.all_headers()
        if _SENSITIVE_HEADER_RE.search(name)
    )


def _sanitize_url(value: str) -> str:
    try:
        parsed = urlsplit(value)
    except ValueError:
        masked = _QUERY_PARAMETER_RE.sub(r"\1[已脱敏]", value)
        return _SENSITIVE_FIELD_RE.sub(r"\1[已脱敏]", masked)
    if not parsed.query:
        return _SENSITIVE_FIELD_RE.sub(r"\1[已脱敏]", value)
    masked_query = "&".join(
        f"{part.split('=', 1)[0]}=[已脱敏]" if "=" in part else part
        for part in parsed.query.split("&")
    )
    masked_url = urlunsplit(parsed._replace(query=masked_query))
    return _SENSITIVE_FIELD_RE.sub(r"\1[已脱敏]", masked_url)


def _sanitize_text(value: str) -> str:
    value = _URL_RE.sub(lambda match: _sanitize_url(match.group(0)), value)
    value = _QUERY_PARAMETER_RE.sub(r"\1=[已脱敏]", value)
    return _SENSITIVE_FIELD_RE.sub(r"\1[已脱敏]", value)


def _render_report(
    url: str, title: str, findings: dict[str, list[dict[str, Any]]]
) -> str:
    names = {
        "console": "控制台错误",
        "pageerror": "页面脚本异常",
        "http": "HTTP 失败响应（状态码 ≥ 400）",
        "requestfailed": "网络请求失败",
    }
    lines = [
        "# 网页控制台与失败请求错误报告",
        "",
        f"- 页面：`{_markdown_cell(_sanitize_url(url))}`",
        f"- 标题：{_markdown_cell(title or '（无标题）')}",
        f"- 错误数量：{sum(len(rows) for rows in findings.values())}",
        "",
        "报告已隐藏网址查询参数值及敏感字段值。",
    ]
    for key, section in names.items():
        rows = findings[key]
        lines.extend(["", f"## {section}", ""])
        if not rows:
            lines.append("未发现。")
            continue
        if key == "console":
            lines.extend(
                ["| 错误信息 | 来源 | 行 | 列 |", "| --- | --- | ---: | ---: |"]
            )
            for row in rows:
                lines.append(
                    "| "
                    + " | ".join(
                        _markdown_cell(str(row[field]))
                        for field in ("message", "url", "line", "column")
                    )
                    + " |"
                )
        elif key == "pageerror":
            lines.extend(["| 异常信息 |", "| --- |"])
            lines.extend(f"| {_markdown_cell(row['error'])} |" for row in rows)
        elif key == "http":
            lines.extend(
                [
                    "| 方法 | 请求网址 | 状态码 | 状态说明 | 敏感请求头（值已脱敏） |",
                    "| --- | --- | ---: | --- | --- |",
                ]
            )
            for row in rows:
                lines.append(
                    "| "
                    + " | ".join(
                        [
                            *(
                                _markdown_cell(str(row[field]))
                                for field in ("method", "url", "status", "status_text")
                            ),
                            _render_sensitive_header_names(row["sensitive_headers"]),
                        ]
                    )
                    + " |"
                )
        else:
            lines.extend(
                [
                    "| 方法 | 请求网址 | 失败原因 | 敏感请求头（值已脱敏） |",
                    "| --- | --- | --- | --- |",
                ]
            )
            for row in rows:
                lines.append(
                    "| "
                    + " | ".join(
                        [
                            *(
                                _markdown_cell(str(row[field]))
                                for field in ("method", "url", "failure")
                            ),
                            _render_sensitive_header_names(row["sensitive_headers"]),
                        ]
                    )
                    + " |"
                )
    return "\n".join(lines) + "\n"


def _markdown_cell(value: str) -> str:
    return value.replace("\\", "\\\\").replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def _render_sensitive_header_names(names: list[str]) -> str:
    return _markdown_cell(", ".join(f"{name}: [已脱敏]" for name in names) or "（无）")
