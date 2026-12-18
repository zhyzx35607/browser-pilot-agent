import csv

from browser_pilot.download_collector.command import (
    _redact_text,
    _redact_url,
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


def test_redact_url_hides_userinfo_and_sensitive_query_values() -> None:
    url = (
        "https://user:password@portal.test/report.csv?region=north"
        "&X-Amz-Signature=signed-value&api_key=secret-value"
    )

    redacted = _redact_url(url)

    assert redacted == (
        "https://REDACTED@portal.test/report.csv?region=north"
        "&X-Amz-Signature=REDACTED&api_key=REDACTED"
    )
    assert "user" not in redacted
    assert "password" not in redacted
    assert "signed-value" not in redacted
    assert "secret-value" not in redacted


def test_redact_url_hides_sensitive_fragment_values() -> None:
    url = "https://portal.test/callback#access_token=secret&state=nonce&section=account"

    redacted = _redact_url(url)

    assert redacted == (
        "https://portal.test/callback#access_token=REDACTED"
        "&state=REDACTED&section=account"
    )
    assert "secret" not in redacted
    assert "nonce" not in redacted


def test_redact_url_handles_sensitive_values_after_fragment_route() -> None:
    url = "https://portal.test/app#/callback?token=secret&view=summary"

    assert _redact_url(url) == "https://portal.test/app#/callback?token=REDACTED&view=summary"


def test_redact_text_handles_urls_embedded_in_error_messages() -> None:
    message = (
        "request failed for (https://user:pass@portal.test/file?access_token=abc&lang=en)."
    )

    redacted = _redact_text(message)

    assert redacted == (
        "request failed for (https://REDACTED@portal.test/file?access_token=REDACTED&lang=en)."
    )


def test_manifest_redacts_urls_without_changing_saved_paths(tmp_path) -> None:
    manifest = write_manifest(
        tmp_path / "manifest.csv",
        [
            {
                "status": "failed",
                "filename": "report.csv",
                "saved_path": "/private/output/report.csv",
                "source_url": "https://user:pass@portal.test/file?token=abc",
                "source_page": "https://portal.test/home?session_id=xyz",
                "error": "failed at https://portal.test/file?api_key=secret",
            }
        ],
    )

    with manifest.open(encoding="utf-8", newline="") as file:
        row = next(csv.DictReader(file))

    assert row["source_url"] == "https://REDACTED@portal.test/file?token=REDACTED"
    assert row["source_page"] == "https://portal.test/home?session_id=REDACTED"
    assert row["error"] == "failed at https://portal.test/file?api_key=REDACTED"
    assert row["saved_path"] == "/private/output/report.csv"
