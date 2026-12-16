from browser_pilot.page_watch.report import (
    compare_text,
    contextualize_text_changes,
    write_text_comparison_report,
)
from browser_pilot.page_watch.store import WatchStore, normalize_page_text


def test_compare_text_reports_additions() -> None:
    assert compare_text("The page says hello.", "The page says hello. New update.") == {
        "added": ["New update."],
        "deleted": [],
        "changed": [],
    }


def test_compare_text_reports_deletions() -> None:
    assert compare_text(
        "The page says hello. Extra detail.", "The page says hello."
    ) == {
        "added": [],
        "deleted": ["Extra detail."],
        "changed": [],
    }


def test_compare_text_pairs_replacements() -> None:
    assert compare_text("The page says hello.", "The page says goodbye.") == {
        "added": [],
        "deleted": [],
        "changed": [("The page says hello.", "The page says goodbye.")],
    }


def test_compare_text_keeps_unrelated_sentence_replacements_separate() -> None:
    before = (
        "Stable: the standard plan is available. "
        "Removed: legacy shipping is free. Price: $10 per month."
    )
    after = (
        "Stable: the standard plan is available. "
        "Added: free returns this week. Price: $15 per month."
    )

    assert compare_text(before, after) == {
        "added": ["Added: free returns this week."],
        "deleted": ["Removed: legacy shipping is free."],
        "changed": [("Price: $10 per month.", "Price: $15 per month.")],
    }


def test_compare_text_reports_unchanged_text() -> None:
    assert compare_text("The page says hello.", "The page says hello.") == {
        "added": [],
        "deleted": [],
        "changed": [],
    }


def test_compare_text_preserves_page_watch_block_replacements(tmp_path) -> None:
    baseline = WatchStore(tmp_path).add(
        "product-price",
        "https://example.test",
        "#watch-content",
        "Current price: $29.99\nLimited-time offer.\nAvailable today.",
        "before-time",
    )
    current = normalize_page_text(
        "Current price: $34.99\nAvailable today.\nNew: free shipping."
    )

    assert baseline.baseline_text == (
        "Current price: $29.99\nLimited-time offer.\nAvailable today."
    )
    assert compare_text(baseline.baseline_text, current) == {
        "added": ["New: free shipping."],
        "deleted": ["Limited-time offer."],
        "changed": [("Current price: $29.99", "Current price: $34.99")],
    }


def test_contextualize_text_changes_includes_neighboring_segments() -> None:
    before = "Stable introduction. Old offer. Price: $10. Stable ending."
    after = "Stable introduction. New offer. Price: $15. Stable ending."

    assert contextualize_text_changes(before, after) == {
        "added": [],
        "deleted": [],
        "changed": [
            (
                "Old offer.",
                "New offer.",
                "前文：Stable introduction.；后文：Price: $10.",
                "前文：Stable introduction.；后文：Price: $15.",
            ),
            (
                "Price: $10.",
                "Price: $15.",
                "前文：Old offer.；后文：Stable ending.",
                "前文：New offer.；后文：Stable ending.",
            )
        ],
    }


def test_contextualize_text_changes_uses_shared_line_segmentation() -> None:
    changes = contextualize_text_changes(
        "First. Value 10.", "First.\nValue 20.\nAdded."
    )

    assert changes["deleted"] == [
        ("First. Value 10.", "无相邻片段")
    ]
    assert changes["added"] == [
        ("First.", "后文：Value 20."),
        ("Value 20.", "前文：First.；后文：Added."),
        ("Added.", "前文：Value 20."),
    ]


def test_contextualize_text_changes_uses_the_matching_duplicate_segment() -> None:
    before = (
        "Opening statement. Duplicate offer. Middle section. "
        "Duplicate offer. Closing statement."
    )
    after = "Opening statement. Duplicate offer. Middle section. Closing statement."

    assert contextualize_text_changes(before, after)["deleted"] == [
        (
            "Duplicate offer.",
            "前文：Middle section.；后文：Closing statement.",
        )
    ]


def test_comparison_report_includes_change_context_in_html_and_markdown(
    tmp_path,
) -> None:
    report_path = write_text_comparison_report(
        tmp_path / "comparison.html",
        before_url="https://example.test/before",
        after_url="https://example.test/after",
        selector="body",
        before_status="ok",
        after_status="ok",
        before_text=(
            "Stable introduction.\nRemoved offer.\nPrice: $10.\nStable ending."
        ),
        after_text=(
            "Stable introduction.\nFree returns this week.\nPrice: $15.\n"
            "Stable ending.\nFinal note."
        ),
        before_captured_at="before-time",
        after_captured_at="after-time",
    )

    html = report_path.read_text(encoding="utf-8")
    markdown = report_path.with_suffix(".md").read_text(encoding="utf-8")
    for report in (html, markdown):
        assert "上下文：前文：Stable introduction.；后文：Price: $15." in report
        assert "上下文：前文：Stable introduction.；后文：Price: $10." in report
        assert "原文上下文：" in report
        assert "前文：Removed offer.；后文：Stable ending." in report
        assert "新文上下文：" in report
        assert "前文：Free returns this week.；后文：Stable ending." in report
        assert "上下文：前文：Stable ending." in report


def test_comparison_report_does_not_claim_missing_text_is_unchanged(
    tmp_path,
) -> None:
    report_path = write_text_comparison_report(
        tmp_path / "comparison.html",
        before_url="https://example.test/before",
        after_url="https://example.test/after",
        selector="body",
        before_status="ok",
        after_status="ok",
        before_text=None,
        after_text=None,
        before_captured_at="before-time",
        after_captured_at="after-time",
    )

    html = report_path.read_text(encoding="utf-8")
    markdown = report_path.with_suffix(".md").read_text(encoding="utf-8")
    assert "采集未完成，无法完整比较" in html
    assert "采集未完成，无法完整比较" in markdown
    assert "未读取到页面文字" in html
    assert "没有文字变化" not in html
    assert "没有文字变化" not in markdown
