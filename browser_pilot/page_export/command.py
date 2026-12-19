"""Print a page from the shared browser profile to a readable PDF."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any

from playwright.sync_api import Page, sync_playwright

from ..browser_session import open_browser_session, save_browser_session


def run_page_export(
    url: str,
    output: str | Path,
    *,
    timeout: int = 30_000,
    headed: bool = False,
    profile: str | Path | None = None,
    landscape: bool = False,
    print_background: bool = True,
) -> dict[str, Any]:
    """Open ``url`` in the shared browser profile and print the whole page."""
    output_path = Path(output).expanduser().resolve()
    if output_path.suffix.lower() != ".pdf":
        raise ValueError("输出路径必须使用 .pdf 扩展名")
    if timeout < 1:
        raise ValueError("--timeout 必须大于 0")
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(
        prefix=f".{output_path.stem}-", dir=output_path.parent
    ) as temporary_directory:
        temporary_path = Path(temporary_directory) / output_path.name
        with sync_playwright() as playwright:
            context = open_browser_session(playwright, headed=headed, profile=profile)
            page = context.new_page()
            try:
                response = page.goto(url, wait_until="load", timeout=timeout)
                if response is not None and response.status >= 400:
                    raise ValueError(f"网页返回 HTTP {response.status}")

                _load_lazy_content(page)
                title = page.title().strip()
                if not title:
                    heading = (
                        page.locator("h1").first.text_content()
                        if page.locator("h1").count()
                        else None
                    )
                    title = heading or "（无标题网页）"
                title = title.strip()
                source_url = page.url
                _add_print_metadata(page, title=title, source_url=source_url)
                page.emulate_media(media="print")
                page.pdf(
                    path=str(temporary_path),
                    format="A4",
                    landscape=landscape,
                    print_background=print_background,
                )
            finally:
                try:
                    save_browser_session(context, profile=profile)
                finally:
                    context.close()

        os.replace(temporary_path, output_path)

    return {"output": output_path, "title": title, "url": source_url}


def _load_lazy_content(page: Page) -> None:
    """Scroll through the document so common viewport-triggered content loads."""
    page.evaluate(
        """async () => {
          let previousHeight = 0;
          let stableRounds = 0;
          for (let step = 0; step < 100 && stableRounds < 2; step += 1) {
            const height = Math.max(document.body.scrollHeight, document.documentElement.scrollHeight);
            window.scrollTo(0, Math.min(height, window.scrollY + Math.max(500, window.innerHeight * 0.8)));
            await new Promise(resolve => setTimeout(resolve, 100));
            const nextHeight = Math.max(document.body.scrollHeight, document.documentElement.scrollHeight);
            stableRounds = nextHeight === previousHeight && window.scrollY + window.innerHeight >= nextHeight
              ? stableRounds + 1 : 0;
            previousHeight = nextHeight;
          }
          await document.fonts.ready;
          window.scrollTo(0, 0);
        }"""
    )


def _add_print_metadata(page: Page, *, title: str, source_url: str) -> None:
    page.evaluate(
        """({ title, sourceUrl }) => {
          const style = document.createElement('style');
          style.textContent = `
            @media print {
              #browser-pilot-page-export-meta {
                display: block !important;
                color: #202124;
                font: 10pt/1.45 Arial, sans-serif;
                border-bottom: 1px solid #aeb4bb;
                margin: 0 0 14mm;
                padding: 0 0 5mm;
                break-inside: avoid;
              }
              #browser-pilot-page-export-meta strong {
                display: block;
                font-size: 19pt;
                line-height: 1.25;
                margin-bottom: 3mm;
              }
              #browser-pilot-page-export-meta span {
                overflow-wrap: anywhere;
                color: #4b5563;
              }
            }
          `;
          document.head.appendChild(style);
          const header = document.createElement('header');
          header.id = 'browser-pilot-page-export-meta';
          header.style.display = 'none';
          const heading = document.createElement('strong');
          heading.textContent = title;
          const source = document.createElement('span');
          source.textContent = `来源网址：${sourceUrl}`;
          header.append(heading, source);
          document.body.prepend(header);
        }""",
        {"title": title, "sourceUrl": source_url},
    )
