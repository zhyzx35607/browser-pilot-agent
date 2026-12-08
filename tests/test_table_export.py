import pytest

from browser_pilot.cli import build_parser


def test_table_export_arguments_cover_url_selectors_and_page_limit() -> None:
    args = build_parser().parse_args(
        [
            "table-export",
            "https://example.test/orders",
            "--table-selector",
            "#orders",
            "--next-selector",
            "#next-page",
            "--max-pages",
            "3",
        ]
    )

    assert args.command == "table-export"
    assert args.url == "https://example.test/orders"
    assert args.table_selector == "#orders"
    assert args.next_selector == "#next-page"
    assert args.max_pages == 3


def test_table_export_help_uses_simplified_chinese_placeholders(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        build_parser().parse_args(["table-export", "--help"])

    assert exit_info.value.code == 0
    help_text = capsys.readouterr().out
    for expected in ("网页地址", "CSS选择器", "CSV路径", "页数", "配置目录"):
        assert expected in help_text
    untranslated_labels = (
        "TABLE_SELECTOR", "OUT", "NEXT_SELECTOR", "MAX_PAGES", "[PROFILE]"
    )
    for untranslated in untranslated_labels:
        assert untranslated not in help_text
