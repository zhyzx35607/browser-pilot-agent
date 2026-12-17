"""Export a URL list as numbered PDFs in one persistent browser session."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from playwright.sync_api import Page, sync_playwright

from ..browser_session import open_browser_session, save_browser_session
from ..page_export.command import _add_print_metadata, _load_lazy_content


def export_url_file(
    urls_file: str | Path,
    output_dir: str | Path,
    *,
    timeout: int = 30_000,
    profile: str | Path | None = None,
    headed: bool = False,
) -> list[dict[str, Any]]:
    """Print each non-comment URL to a numbered PDF, continuing after failures."""
    if timeout < 1:
        raise ValueError("--timeout 必须大于 0")

    source = Path(urls_file).expanduser()
    urls = _read_urls(source)
    if not urls:
        raise ValueError("网址清单中没有可用网址")

    destination = Path(output_dir).expanduser().resolve()
    destination.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, Any]] = []

    with sync_playwright() as playwright:
        context = open_browser_session(
            playwright,
            headed=headed,
            profile=profile,
        )
        try:
            for index, url in enumerate(urls, start=1):
                output_path = destination / f"{index:04d}.pdf"
                page: Page | None = None
                try:
                    output_path.unlink(missing_ok=True)
                    page = context.new_page()
                    response = page.goto(url, wait_until="load", timeout=timeout)
                    if response is not None and response.status >= 400:
                        raise ValueError(f"网页返回 HTTP {response.status}")

                    _print_page(page, output_path)
                    results.append(
                        {
                            "ok": True,
                            "url": url,
                            "output": str(output_path),
                            "error": "",
                        }
                    )
                except Exception as exc:
                    try:
                        output_path.unlink(missing_ok=True)
                    except OSError:
                        pass
                    results.append(
                        {
                            "ok": False,
                            "url": url,
                            "output": str(output_path),
                            "error": str(exc) or type(exc).__name__,
                        }
                    )
                finally:
                    if page is not None:
                        try:
                            page.close()
                        except Exception:
                            pass
        finally:
            try:
                save_browser_session(context, profile=profile)
            finally:
                context.close()

    return results


def _read_urls(source: Path) -> list[str]:
    urls: list[str] = []
    for line in source.read_text(encoding="utf-8").splitlines():
        url = line.strip()
        if url and not url.startswith("#"):
            urls.append(url)
    return urls


def _print_page(page: Page, output_path: Path) -> None:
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
        path=str(output_path),
        format="A4",
        print_background=True,
    )
