"""Write readable HTML and machine-readable accessibility reports."""

from __future__ import annotations

import csv
import json
from collections import Counter
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from typing import Any


SEVERITIES = ("critical", "serious", "moderate", "minor")
SEVERITY_LABELS = {
    "critical": "紧急",
    "serious": "严重",
    "moderate": "警告",
    "minor": "提示",
}
FIELDS = (
    ("severity", "严重程度"),
    ("issue", "问题代码"),
    ("label", "问题"),
    ("element", "元素"),
    ("selector", "元素定位"),
    ("detail", "说明"),
    ("help", "建议修复"),
    ("region", "区域代码"),
    ("region_label", "区域"),
)


def write_accessibility_report(
    output: str | Path,
    rows: list[dict[str, str]],
    source_url: str,
) -> dict[str, Any]:
    """Write JSON, CSV, or a self-contained HTML report with companion CSV.

    An extensionless output is treated as a basename and produces ``.html``
    and ``.csv`` files. A ``.json`` or ``.csv`` output writes only that format.
    """
    target = Path(output).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    suffix = target.suffix.casefold()
    if suffix == ".json":
        payload = _payload(rows, source_url)
        target.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return _result(rows, source_url, json_path=target)
    if suffix == ".csv":
        _write_csv(target, rows)
        return _result(rows, source_url, csv_path=target)

    base = target.with_suffix("") if suffix in {".html", ".htm"} else target
    html_path = base.with_suffix(".html")
    csv_path = base.with_suffix(".csv")
    _write_csv(csv_path, rows)
    payload = _payload(rows, source_url)
    html_path.write_text(_render_html(payload, csv_path.name), encoding="utf-8")
    return _result(rows, source_url, html_path=html_path, csv_path=csv_path)


def _payload(rows: list[dict[str, str]], source_url: str) -> dict[str, Any]:
    counts = Counter(row.get("severity", "minor") for row in rows)
    return {
        "source_url": source_url,
        "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "total": len(rows),
        "severity_counts": {severity: counts.get(severity, 0) for severity in SEVERITIES},
        "issues": rows,
    }


def _result(
    rows: list[dict[str, str]],
    source_url: str,
    *,
    html_path: Path | None = None,
    json_path: Path | None = None,
    csv_path: Path | None = None,
) -> dict[str, Any]:
    payload = _payload(rows, source_url)
    return {
        "html": html_path,
        "json": json_path,
        "csv": csv_path,
        "issues": len(rows),
        "severity_counts": payload["severity_counts"],
        "source_url": source_url,
    }


def _write_csv(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(
            file,
            fieldnames=[field for field, _ in FIELDS],
            lineterminator="\n",
            extrasaction="ignore",
        )
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    **row,
                    "region": row.get("region", ""),
                    "region_label": _region_label(row),
                    "severity": row.get("severity_label")
                    or SEVERITY_LABELS.get(row.get("severity", ""), row.get("severity", "")),
                }
            )


def _render_html(payload: dict[str, Any], csv_name: str) -> str:
    rows = payload["issues"]
    counts = payload["severity_counts"]
    groups: dict[str, list[dict[str, str]]] = {}
    issue_codes: list[str] = []
    for row in rows:
        region_identity = str(row.get("region") or _region_label(row))
        groups.setdefault(region_identity, []).append(row)
        issue_code = _issue_code(row)
        if issue_code not in issue_codes:
            issue_codes.append(issue_code)

    summary = "　".join(
        f"{SEVERITY_LABELS[level]}：{count}" for level, count in counts.items()
    )
    sections = "\n".join(
        f'<section class="table-wrap region-section" role="region" aria-label="{escape(_region_label(grouped_rows[0]), quote=True)}">'
        f'<h2 class="region-heading">{escape(_region_label(grouped_rows[0]))}</h2>'
        '<table><thead><tr><th>严重程度</th><th>问题</th><th>元素</th><th>元素定位</th><th>说明</th><th>建议修复</th></tr></thead>'
        '<tbody>'
        + "\n".join(_render_row(row) for row in grouped_rows)
        + "</tbody></table></section>"
        for grouped_rows in groups.values()
    )
    options = "\n".join(
        f'<option value="{escape(issue_code, quote=True)}" data-issue="{escape(issue_code, quote=True)}">'
        f'{escape(issue_code or "（未提供问题代码）")}</option>'
        for issue_code in issue_codes
    )
    source = escape(payload["source_url"])
    checked_at = escape(payload["checked_at"])
    safe_csv = escape(csv_name, quote=True)
    empty_message = "没有发现这组常见问题。" if not rows else "没有符合筛选条件的问题。"
    empty_state_hidden = "" if not rows else " hidden"
    return f"""<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>网页可访问性检查报告</title>
<style>
  :root {{ color-scheme: light; font-family: system-ui, -apple-system, "Microsoft YaHei", sans-serif; color: #172033; background: #f4f6fa; }}
  body {{ max-width: 1440px; margin: 32px auto; padding: 0 20px; }}
  h1 {{ margin-bottom: 8px; }}
  .meta, .summary {{ background: white; border: 1px solid #dce2ec; border-radius: 10px; padding: 16px 20px; margin: 16px 0; overflow-wrap: anywhere; }}
  .summary strong {{ font-size: 1.15rem; }}
  .filters {{ display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-top: 14px; }}
  .filters select {{ max-width: 100%; padding: 6px 8px; border: 1px solid #aeb9ca; border-radius: 6px; background: white; color: inherit; }}
  .filter-count {{ color: #4c596d; }}
  .table-wrap {{ overflow-x: auto; background: white; border: 1px solid #dce2ec; border-radius: 10px; margin: 16px 0; }}
  .region-heading {{ margin: 0; padding: 14px 16px; border-bottom: 1px solid #e7ebf1; background: #f7f9fc; color: #273751; font-size: 1rem; }}
  table {{ border-collapse: collapse; width: 100%; min-width: 980px; }}
  th, td {{ text-align: left; vertical-align: top; padding: 11px 12px; border-bottom: 1px solid #e7ebf1; }}
  th {{ position: sticky; top: 0; background: #edf1f7; }}
  td {{ overflow-wrap: anywhere; max-width: 320px; }}
  tr:last-child td {{ border-bottom: 0; }}
  .badge {{ display: inline-block; padding: 3px 8px; border-radius: 20px; white-space: nowrap; font-weight: 650; }}
  .critical, .serious {{ color: #a52222; background: #fde7e7; }}
  .moderate {{ color: #805200; background: #fff1cf; }}
  .minor {{ color: #4c596d; background: #edf0f4; }}
  .empty {{ text-align: center; color: #4c596d; padding: 28px; background: white; border: 1px solid #dce2ec; border-radius: 10px; }}
  code {{ white-space: pre-wrap; }} a {{ color: #1759a6; }}
</style>
<body>
  <h1>网页可访问性检查报告</h1>
  <section class="meta"><strong>检查页面</strong><p>{source}</p><p>检查时间：{checked_at}</p><p>检查到 {payload['total']} 项问题。定位信息为当前页面的 CSS 选择器，可在开发者工具中使用。</p></section>
  <section class="summary"><strong>严重程度统计</strong><p>{summary}</p><a href="{safe_csv}">下载 CSV 清单</a>
    <div class="filters"><label for="issue-filter">按问题类型筛选</label><select id="issue-filter"><option value="all" data-all="true">全部问题类型</option>{options}</select><span id="filter-count" class="filter-count" aria-live="polite"></span></div>
  </section>
  <div id="empty-state" class="empty" role="status"{empty_state_hidden}>{empty_message}</div>
  {sections}
  <p>检查依据常见页面规则提供线索，不能替代完整的无障碍审计。对比度使用页面计算样式估算；图片、渐变背景和复杂透明叠加请人工复核。</p>
  <script>
    const issueFilter = document.getElementById('issue-filter');
    const findingRows = Array.from(document.querySelectorAll('tr.finding'));
    const regionSections = Array.from(document.querySelectorAll('.region-section'));
    const emptyState = document.getElementById('empty-state');
    const filterCount = document.getElementById('filter-count');
    const applyIssueFilter = () => {{
      const selected = issueFilter.selectedOptions[0];
      const showAll = selected.dataset.all === 'true';
      let visibleCount = 0;
      for (const row of findingRows) {{
        const visible = showAll || row.dataset.issue === selected.value;
        row.hidden = !visible;
        if (visible) visibleCount += 1;
      }}
      for (const section of regionSections) {{
        section.hidden = !section.querySelector('tr.finding:not([hidden])');
      }}
      emptyState.hidden = visibleCount > 0;
      filterCount.textContent = `显示 ${{visibleCount}} / ${{findingRows.length}} 项问题`;
    }};
    issueFilter.addEventListener('change', applyIssueFilter);
    applyIssueFilter();
  </script>
</body></html>
"""


def _render_row(row: dict[str, str]) -> str:
    severity = row.get("severity", "minor")
    severity_label = row.get("severity_label") or SEVERITY_LABELS.get(severity, severity)
    issue_code = _issue_code(row)
    cells = (
        f'<td><span class="badge {escape(severity, quote=True)}">{escape(severity_label)}</span></td>',
        f'<td>{escape(row.get("label", row.get("issue", "")))}</td>',
        f'<td>{escape(row.get("element", ""))}</td>',
        f'<td><code>{escape(row.get("selector", ""))}</code></td>',
        f'<td>{escape(row.get("detail", ""))}</td>',
        f'<td>{escape(row.get("help", ""))}</td>',
    )
    return f'<tr class="finding" data-issue="{escape(issue_code, quote=True)}">' + "".join(cells) + "</tr>"


def _issue_code(row: dict[str, str]) -> str:
    return str(row.get("issue") or "")


def _region_label(row: dict[str, str]) -> str:
    return str(row.get("region_label") or row.get("region") or "未标记区域")
