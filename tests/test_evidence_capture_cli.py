from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image
from playwright.sync_api import sync_playwright

PROJECT_ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(shutil.which("pdftotext") is None, reason="需要 pdftotext 检查 PDF")
def test_evidence_capture_cli_exports_batch_pdf_and_element_html(tmp_path: Path) -> None:
    fixture_dir = PROJECT_ROOT / "examples" / "screenshot_gallery"
    urls = [
        (fixture_dir / "index.html").as_uri(),
        (fixture_dir / "studio.html").as_uri(),
    ]
    output_dir = tmp_path / "batch"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "browser_pilot.cli",
            "evidence-capture",
            *urls,
            "--out",
            str(output_dir),
            "--format",
            "pdf",
            "--profile",
            str(tmp_path / "profile"),
        ],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=120,
    )

    assert result.returncode == 0, f"{result.stdout}\n{result.stderr}"
    report = output_dir / "evidence.html"
    pdf = output_dir / "evidence.pdf"
    screenshots = sorted((output_dir / "images").glob("*.png"))
    assert report.is_file()
    assert len(screenshots) == 2
    assert all(path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n") for path in screenshots)
    with Image.open(screenshots[0]) as full_page_image:
        assert full_page_image.width == 1280
        assert full_page_image.height > 800

    html = report.read_text(encoding="utf-8")
    assert "野间家居 · 日常器物" in html
    assert "野间家居 · 空间方案" in html
    assert all(url in html for url in urls)
    assert re.search(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", html)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(report.as_uri(), wait_until="load")
        assert page.locator("img").count() == 2
        assert page.locator("img").evaluate_all(
            "images => images.every(image => image.complete && image.naturalWidth > 0)"
        )
        assert page.locator("a.source").evaluate_all(
            "links => links.map(link => link.getAttribute('href'))"
        ) == urls
        assert page.locator("figure > a").evaluate_all(
            "links => links.every(link => link.target === '_blank' && link.href === link.querySelector('img').src)"
        )
        browser.close()

    extracted = subprocess.run(
        ["pdftotext", "-enc", "UTF-8", str(pdf), "-"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout
    normalized_pdf_text = re.sub(r"\s+", "", extracted)
    assert "野间家居 · 日常器物" in extracted
    assert "野间家居 · 空间方案" in extracted
    assert all(url in normalized_pdf_text for url in urls)
    assert len([page for page in extracted.split("\f") if page.strip()]) >= 2

    element_dir = tmp_path / "element"
    element_result = subprocess.run(
        [
            sys.executable,
            "-m",
            "browser_pilot.cli",
            "evidence-capture",
            urls[0],
            "--selector",
            "h1",
            "--out",
            str(element_dir),
            "--format",
            "html",
            "--profile",
            str(tmp_path / "element-profile"),
        ],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=120,
    )
    assert element_result.returncode == 0, f"{element_result.stdout}\n{element_result.stderr}"
    assert (element_dir / "evidence.html").is_file()
    element_screenshots = list((element_dir / "images").glob("*.png"))
    assert len(element_screenshots) == 1
    assert element_screenshots[0].read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    with Image.open(element_screenshots[0]) as element_image:
        assert 0 < element_image.width < 1280
        assert 0 < element_image.height < 800
