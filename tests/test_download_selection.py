import csv

from browser_pilot.download_collector.command import (
    select_links,
    unique_filename,
    write_manifest,
)


def test_select_links_by_number_or_filename_glob() -> None:
    links = [
        {"filename": "invoice-2026.pdf", "label": "January invoice", "url": "/one"},
        {"filename": "summary.csv", "label": "Summary", "url": "/two"},
        {"filename": "INVOICE-2025.PDF", "label": "Old invoice", "url": "/three"},
    ]

    assert select_links(links, selection="1,3") == [links[0], links[2]]
    assert select_links(links, filename_pattern="invoice-*.pdf") == [links[0], links[2]]


def test_unique_filename_sanitizes_paths_and_keeps_both_files(tmp_path) -> None:
    (tmp_path / "report.csv").write_text("first", encoding="utf-8")

    saved = unique_filename(tmp_path, "../../report.csv")

    assert saved.name == "report_2.csv"
    assert saved.parent == tmp_path


def test_manifest_records_completed_and_failed_downloads(tmp_path) -> None:
    manifest = tmp_path / "downloads.csv"
    write_manifest(
        manifest,
        [
            {
                "status": "completed",
                "filename": "report.csv",
                "source_url": "https://portal.test/reports/1",
                "source_page": "https://portal.test/reports",
                "saved_path": "/downloads/report.csv",
                "error": "",
            },
            {
                "status": "failed",
                "filename": "missing.pdf",
                "source_url": "https://portal.test/missing.pdf",
                "source_page": "https://portal.test/reports",
                "saved_path": "",
                "error": "HTTP 404",
            },
        ],
    )

    with manifest.open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    assert [row["status"] for row in rows] == ["completed", "failed"]
    assert rows[0]["filename"] == "report.csv"
    assert rows[1]["error"] == "HTTP 404"
