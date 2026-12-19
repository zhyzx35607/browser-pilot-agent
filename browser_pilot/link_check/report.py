"""Write a clickable HTML report and an Excel-friendly CSV link inventory."""

from __future__ import annotations

import csv
from collections import Counter
from html import escape
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit


FIELDS = [
    ("source_url", "来源页面"),
    ("link_text", "链接文字"),
    ("raw_href", "页面中的地址"),
    ("target_url", "解析后的目标"),
    ("final_url", "最终跳转目标"),
    ("http_status", "HTTP 状态"),
    ("status", "检查结果"),
    ("kind", "类型"),
    ("detail", "说明"),
]


def write_link_check_report(
    output: str | Path,
    rows: list[dict[str, str]],
    source_urls: list[str],
) -> dict[str, Any]:
    """Write paired HTML/CSV reports from checked links."""
    html_path = Path(output).expanduser().resolve()
    if html_path.suffix.casefold() != ".html":
        raise ValueError("报告输出路径必须使用 .html 扩展名")
    csv_path = html_path.with_suffix(".csv")
    html_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(
            file,
            fieldnames=[key for key, _ in FIELDS],
            lineterminator="\n",
        )
        writer.writeheader()
        writer.writerows(rows)
    counts = Counter(row["status"] for row in rows)
    links_checked = sum(row["kind"] != "来源页面" for row in rows)
    html_path.write_text(
        _render_html(rows, source_urls, counts, csv_path.name), encoding="utf-8"
    )
    return {
        "html": html_path,
        "csv": csv_path,
        "links_checked": links_checked,
        "issues": sum(count for status, count in counts.items() if status not in {"正常", "未检查"}),
        "counts": dict(counts),
        "source_urls": source_urls,
    }


def _render_html(
    rows: list[dict[str, str]],
    source_urls: list[str],
    counts: Counter[str],
    csv_name: str,
) -> str:
    total_issue = sum(count for status, count in counts.items() if status not in {"正常", "未检查"})
    summary = "　".join(
        f"{escape(name)}：{count}"
        for name, count in sorted(counts.items())
    ) or "未发现链接"
    body = "\n".join(_render_row(row) for row in rows)
    visited = "\n".join(
        f"<li>{_link(url, url) if _is_web_url(url) else escape(url)}</li>"
        for url in source_urls
    ) or "<li>没有成功打开来源页面</li>"
    return f"""<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>网页链接检查报告</title>
<style>
  :root {{ color-scheme: light; font-family: system-ui, -apple-system, "Microsoft YaHei", sans-serif; color: #172033; background: #f4f6fa; }}
  body {{ max-width: 1440px; margin: 32px auto; padding: 0 20px; }}
  h1 {{ margin-bottom: 8px; }}
  .summary, .sources {{ background: white; border: 1px solid #dce2ec; border-radius: 10px; padding: 16px 20px; margin: 16px 0; }}
  .summary strong {{ font-size: 1.15rem; }}
  .table-wrap {{ overflow-x: auto; background: white; border: 1px solid #dce2ec; border-radius: 10px; }}
  table {{ border-collapse: collapse; width: 100%; min-width: 1050px; }}
  th, td {{ text-align: left; vertical-align: top; padding: 11px 12px; border-bottom: 1px solid #e7ebf1; }}
  th {{ position: sticky; top: 0; background: #edf1f7; }}
  td {{ overflow-wrap: anywhere; max-width: 300px; }}
  tr:last-child td {{ border-bottom: 0; }}
  .badge {{ display: inline-block; padding: 3px 8px; border-radius: 20px; white-space: nowrap; font-weight: 650; }}
  .正常 {{ color: #17663b; background: #e4f5eb; }} .确认失效 {{ color: #a52222; background: #fde7e7; }}
  .需要登录, .请求受限 {{ color: #805200; background: #fff1cf; }} .网络不可达 {{ color: #663f8c; background: #f0e8fa; }}
  .未检查 {{ color: #4c596d; background: #edf0f4; }}
  a {{ color: #1759a6; }}
</style>
<body>
  <h1>网页链接检查报告</h1>
  <p>检查了 {len(source_urls)} 个指定来源页面，共发现 {sum(row["kind"] != "来源页面" for row in rows)} 条链接；问题项 {total_issue} 条。扫描范围仅限输入页面，不会递归扩展。</p>
  <p>“确认失效”表示非身份验证或访问限制类 HTTP 4xx/5xx 响应，或目标锚点不存在；“需要登录”对应 HTTP 401/407；“请求受限”对应 HTTP 403/429；“网络不可达”表示请求失败或超时；“未检查”表示非网页地址或无法解析的地址。网络错误可能是暂时状况，修复前请复核目标。</p>
  <section class="summary"><strong>结果统计</strong><p>{summary}</p><a href="{escape(csv_name, quote=True)}">下载 CSV 清单</a></section>
  <section class="sources"><strong>来源页面</strong><ul>{visited}</ul></section>
  <div class="table-wrap"><table>
    <thead><tr><th>结果</th><th>类型</th><th>链接文字</th><th>页面中的地址</th><th>检查目标 / 跳转目标</th><th>HTTP</th><th>来源页面</th><th>说明</th></tr></thead>
    <tbody>{body}</tbody>
  </table></div>
</body></html>
"""


def _render_row(row: dict[str, str]) -> str:
    target = row["target_url"]
    final = row["final_url"]
    target_link = _link(target, "打开目标") if _is_web_url(target) else escape(target)
    if final and final != target:
        final_link = _link(final, final) if _is_web_url(final) else escape(final)
        target_link += f'<br><span>跳转至：</span> {final_link}'
    source_url = row["source_url"]
    source_link = (
        _link(source_url, source_url)
        if _is_web_url(source_url)
        else escape(source_url)
    )
    status = row["status"]
    return "<tr>" + "".join(
        [
            f'<td><span class="badge {escape(status, quote=True)}">{escape(status)}</span></td>',
            f'<td>{escape(row["kind"])}</td>',
            f'<td>{escape(row["link_text"])}</td>',
            f'<td><code>{escape(row["raw_href"])}</code></td>',
            f'<td>{target_link}</td>',
            f'<td>{escape(row["http_status"])}</td>',
            f'<td>{source_link}</td>',
            f'<td>{escape(row["detail"])}</td>',
        ]
    ) + "</tr>"


def _link(url: str, label: str) -> str:
    return f'<a href="{escape(url, quote=True)}">{escape(label)}</a>'


def _is_web_url(url: str) -> bool:
    try:
        return urlsplit(url).scheme.casefold() in {"http", "https"}
    except ValueError:
        return False
