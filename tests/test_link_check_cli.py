from __future__ import annotations

import csv
import sys
from pathlib import Path

from browser_pilot import cli
from browser_pilot.link_check import command
from browser_pilot.link_check.report import write_link_check_report


def test_check_links_cli_reads_urls_file_reports_summary_and_csv(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    first_url = "https://first.example.test/guide"
    second_url = "https://second.example.test/guide"
    urls_file = tmp_path / "urls.txt"
    urls_file.write_text(
        f"\n# comment\n{second_url}\n  # indented comment\n", encoding="utf-8"
    )
    output_dir = tmp_path / "reports"
    profile = tmp_path / "profile"
    rows = [
        {
            "source_url": first_url,
            "link_text": "首页",
            "raw_href": "/home",
            "target_url": "https://first.example.test/home",
            "final_url": "https://first.example.test/home",
            "http_status": "200",
            "status": "正常",
            "kind": "链接",
            "detail": "",
        },
        {
            "source_url": first_url,
            "link_text": "不存在的页面",
            "raw_href": "/missing",
            "target_url": "https://first.example.test/missing",
            "final_url": "https://first.example.test/missing",
            "http_status": "404",
            "status": "确认失效",
            "kind": "链接",
            "detail": "HTTP 404",
        },
        {
            "source_url": second_url,
            "link_text": "离线页面",
            "raw_href": "https://offline.example.test/",
            "target_url": "https://offline.example.test/",
            "final_url": "",
            "http_status": "",
            "status": "网络不可达",
            "kind": "链接",
            "detail": "无法连接目标网页",
        },
        {
            "source_url": second_url,
            "link_text": "邮件",
            "raw_href": "mailto:help@example.test",
            "target_url": "mailto:help@example.test",
            "final_url": "",
            "http_status": "",
            "status": "未检查",
            "kind": "链接",
            "detail": "非网页地址",
        },
    ]
    calls: list[tuple[list[str], Path, dict[str, object]]] = []

    def run_link_check(
        urls: list[str], output: Path, **options: object
    ) -> dict[str, object]:
        calls.append((urls, output, options))
        result = write_link_check_report(output, rows, urls)
        result["source_pages"] = len(urls)
        return result

    monkeypatch.setattr(command, "run_link_check", run_link_check)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "browser-pilot",
            "check-links",
            first_url,
            "--urls-file",
            str(urls_file),
            "--out",
            str(output_dir),
            "--profile",
            str(profile),
            "--timeout",
            "2500",
            "--headed",
        ],
    )

    assert cli.main() == 0

    assert len(calls) == 1
    urls, report_path, options = calls[0]
    assert urls == [first_url, second_url]
    assert report_path == output_dir / "report.html"
    assert options["profile"] == profile
    assert options["timeout_ms"] == 2500
    assert options["headed"] is True

    output = capsys.readouterr().out
    assert "检查完成：来源页面 2 个，链接 4 条。" in output
    assert "需处理项目：2 条" in output
    assert "状态统计：正常 1 条，确认失效 1 条，网络不可达 1 条，未检查 1 条" in output
    assert f"HTML 报告：{output_dir / 'report.html'}" in output
    assert f"CSV 清单：{output_dir / 'report.csv'}" in output

    with (output_dir / "report.csv").open(encoding="utf-8-sig", newline="") as file:
        csv_rows = list(csv.DictReader(file))
    assert [(row["raw_href"], row["status"]) for row in csv_rows] == [
        ("/home", "正常"),
        ("/missing", "确认失效"),
        ("https://offline.example.test/", "网络不可达"),
        ("mailto:help@example.test", "未检查"),
    ]
    assert csv_rows[1]["http_status"] == "404"
    assert csv_rows[2]["detail"] == "无法连接目标网页"


def test_check_links_cli_reports_missing_input_failures(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    def unexpected_check(*args: object, **kwargs: object) -> None:
        raise AssertionError("link checking should not start for invalid input")

    monkeypatch.setattr(command, "run_link_check", unexpected_check)
    monkeypatch.setattr(sys, "argv", ["browser-pilot", "check-links"])
    assert cli.main() == 2
    assert "请在命令后提供一个或多个网址" in capsys.readouterr().err

    missing_urls_file = tmp_path / "missing.txt"
    monkeypatch.setattr(
        sys,
        "argv",
        ["browser-pilot", "check-links", "--urls-file", str(missing_urls_file)],
    )
    assert cli.main() == 2
    error = capsys.readouterr().err
    assert "无法读取网址清单" in error
    assert str(missing_urls_file) in error
