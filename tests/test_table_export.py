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
