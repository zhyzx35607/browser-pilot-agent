from browser_pilot.page_watch.report import compare_text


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
