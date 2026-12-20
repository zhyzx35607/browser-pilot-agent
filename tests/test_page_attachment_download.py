import json
from pathlib import Path
from types import SimpleNamespace

import browser_pilot.linked_downloads.command as linked_downloads
from browser_pilot.linked_downloads.command import (
    _discover_links,
    _filter_links,
    _print_links,
    _select_links,
    _unique_path,
)


class _Locator:
    def __init__(self, records: list[dict[str, object]]) -> None:
        self._records = records

    def evaluate_all(self, _script: str) -> list[dict[str, object]]:
        return self._records


class _Page:
    def __init__(self, anchors: list[dict[str, object]]) -> None:
        self._anchors = anchors

    def goto(self, _url: str, *, wait_until: str) -> None:
        assert wait_until == "domcontentloaded"

    def locator(self, selector: str) -> _Locator:
        assert selector == "a[href]"
        return _Locator(self._anchors)


class _Context:
    def __init__(self, page: _Page) -> None:
        self.pages = [page]

    def storage_state(self, *, path: str) -> None:
        Path(path).write_text("{}", encoding="utf-8")

    def close(self) -> None:
        pass


class _PlaywrightManager:
    def __init__(self, context: _Context) -> None:
        self.chromium = SimpleNamespace(
            launch_persistent_context=lambda *_args, **_kwargs: context
        )

    def __enter__(self):
        return self

    def __exit__(self, *_args: object) -> None:
        pass


def test_selection_numbers_match_filtered_candidates_and_preserve_requested_order(
    capsys,
) -> None:
    links = [
        {
            "index": 2,
            "target": "https://portal.test/annual.pdf",
            "text": "Annual report",
            "download": "",
            "type": "",
        },
        {
            "index": 5,
            "target": "https://portal.test/home",
            "text": "Home",
            "download": "",
            "type": "",
        },
        {
            "index": 8,
            "target": "https://portal.test/budget.xlsx",
            "text": "Budget",
            "download": "",
            "type": "",
        },
    ]

    candidates = _filter_links(links, name_filter=None, type_filter="pdf")

    assert candidates == [links[0]]
    assert _select_links(candidates, "1") == [links[0]]
    assert _select_links(links, "3,1,3") == [links[2], links[0]]

    spreadsheet_candidates = _filter_links(links, name_filter=None, type_filter="xlsx")

    assert spreadsheet_candidates == [links[2]]
    _print_links(spreadsheet_candidates)
    assert capsys.readouterr().out.splitlines() == [
        "找到 1 个匹配的文件链接：",
        "  1. Budget — https://portal.test/budget.xlsx",
    ]
    assert _select_links(spreadsheet_candidates, "1") == [links[2]]


def test_discovery_keeps_file_links_and_ignores_ordinary_navigation() -> None:
    page = _Page(
        [
            {
                "index": 0,
                "target": "https://portal.test/files/年度报告.pdf?token=private",
                "text": "年度资料",
                "download": "",
                "type": "",
                "title": "",
            },
            {
                "index": 1,
                "target": "https://portal.test/export?id=42",
                "text": "导出数据",
                "download": "data.csv",
                "type": "",
                "title": "",
            },
            {
                "index": 2,
                "target": "https://portal.test/account",
                "text": "Account",
                "download": "",
                "type": "",
                "title": "",
            },
        ]
    )

    links = _discover_links(page)

    assert [link["index"] for link in links] == [0, 1]
    assert [link["target"] for link in links] == [
        "https://portal.test/files/年度报告.pdf?token=private",
        "https://portal.test/export?id=42",
    ]


def test_unique_path_decodes_and_deduplicates_chinese_filename(tmp_path: Path) -> None:
    existing = tmp_path / "年度报告.pdf"
    existing.write_bytes(b"existing")

    unique = _unique_path(tmp_path, "%E5%B9%B4%E5%BA%A6%E6%8A%A5%E5%91%8A.pdf")

    assert unique.name == "年度报告_2.pdf"
    assert unique.parent == tmp_path
    assert not unique.exists()


def test_unique_path_preserves_an_existing_manifest(tmp_path: Path) -> None:
    existing = tmp_path / "download-manifest.json"
    existing.write_text("previous manifest", encoding="utf-8")

    unique = _unique_path(tmp_path, "download-manifest.json")

    assert unique.name == "download-manifest_2.json"
    assert existing.read_text(encoding="utf-8") == "previous manifest"


def test_download_results_and_manifest_keep_success_and_failure_consistent(
    monkeypatch, tmp_path: Path
) -> None:
    page = _Page(
        [
            {
                "index": 0,
                "target": "https://portal.test/报告.pdf?token=private",
                "text": "Annual report",
                "download": "",
                "type": "",
                "title": "",
            },
            {
                "index": 1,
                "target": "https://portal.test/missing.pdf",
                "text": "Missing file",
                "download": "",
                "type": "",
                "title": "",
            },
        ]
    )
    context = _Context(page)
    monkeypatch.setattr(
        linked_downloads, "sync_playwright", lambda: _PlaywrightManager(context)
    )
    output_dir = tmp_path / "downloads"
    output_dir.mkdir()
    existing_manifest = output_dir / "download-manifest.json"
    existing_manifest.write_text("previous manifest", encoding="utf-8")

    def download(_context, _page, _source_url, link, output_dir):
        if link["index"] == 1:
            raise ValueError("HTTP 404")
        saved_path = output_dir / "报告.pdf"
        saved_path.write_bytes(b"report")
        return {"filename": saved_path.name, "path": str(saved_path), "size": 6}

    monkeypatch.setattr(linked_downloads, "_download_link", download)

    result = linked_downloads.run_linked_downloads(
        "https://portal.test/reports?token=source-secret",
        out=output_dir,
        profile=tmp_path / "profile",
        selection="all",
    )

    results = result["results"]
    manifest_path = Path(result["manifest"])
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert [item["status"] for item in results] == ["success", "failure"]
    assert len(result["downloaded"]) == 1
    assert len(result["failed"]) == 1
    assert manifest["results"] == results
    assert manifest_path.name == "download-manifest_2.json"
    assert existing_manifest.read_text(encoding="utf-8") == "previous manifest"
    assert results[0]["path"].endswith("报告.pdf")
    assert results[1]["path"] == ""
    assert "source-secret" not in manifest_path.read_text(encoding="utf-8")
    assert "private" not in manifest_path.read_text(encoding="utf-8")
    assert results == [
        {
            "source_page": "https://portal.test/reports?token=REDACTED",
            "attachment_url": "https://portal.test/报告.pdf?token=REDACTED",
            "path": str(output_dir / "报告.pdf"),
            "status": "success",
            "error": "",
        },
        {
            "source_page": "https://portal.test/reports?token=REDACTED",
            "attachment_url": "https://portal.test/missing.pdf",
            "path": "",
            "status": "failure",
            "error": "HTTP 404",
        },
    ]
