from __future__ import annotations

import csv
from pathlib import Path

from browser_pilot.link_check.report import write_link_check_report


def test_report_keeps_source_link_text_targets_and_csv_values(tmp_path: Path) -> None:
    source = "http://127.0.0.1:8765/guide/index.html"
    target = "http://127.0.0.1:8765/manual.html#shipping"
    final = "http://127.0.0.1:8765/manual-current.html#shipping"
    rows = [
        {
            "source_url": source,
            "link_text": "查看中文说明 & 点击",
            "raw_href": "../manual.html#shipping",
            "target_url": target,
            "final_url": final,
            "http_status": "200",
            "status": "正常",
            "kind": "网页链接",
            "detail": "已跳转至最终目标",
        },
        {
            "source_url": source,
            "link_text": "错误锚点, 继续查看",
            "raw_href": "#missing-section",
            "target_url": source + "#missing-section",
            "final_url": "",
            "http_status": "200",
            "status": "确认失效",
            "kind": "页面锚点",
            "detail": '缺少 "missing-section" 锚点',
        },
    ]

    result = write_link_check_report(tmp_path / "report.html", rows, [source])

    html = result["html"].read_text(encoding="utf-8")
    assert '<a href="http://127.0.0.1:8765/guide/index.html">' in html
    assert "查看中文说明 &amp; 点击" in html
    assert "../manual.html#shipping" in html
    assert f'<a href="{target}">打开目标</a>' in html
    assert f'<a href="{final}">{final}</a>' in html
    assert "确认失效" in html and "错误锚点, 继续查看" in html
    assert "HTTP 401/407" in html
    assert "HTTP 403/429" in html
    assert "修复前请复核目标" in html

    with result["csv"].open(encoding="utf-8-sig", newline="") as file:
        csv_rows = list(csv.DictReader(file))
    assert [(row["raw_href"], row["status"]) for row in csv_rows] == [
        ("../manual.html#shipping", "正常"),
        ("#missing-section", "确认失效"),
    ]
    assert csv_rows[1]["link_text"] == "错误锚点, 继续查看"
    assert csv_rows[0]["final_url"] == final
    assert result["counts"] == {"正常": 1, "确认失效": 1}
