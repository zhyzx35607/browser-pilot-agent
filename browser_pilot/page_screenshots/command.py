"""Capture screenshots for URLs listed in a UTF-8 text file."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..evidence_capture.command import capture_pages


def capture_url_file(
    urls_file: str | Path,
    output_dir: str | Path,
    *,
    timeout: int = 30_000,
    profile: str | Path | None = None,
    headed: bool = False,
) -> list[dict[str, Any]]:
    """Capture each non-comment URL in a UTF-8 text file.

    Blank lines and lines whose first non-whitespace character is ``#`` are
    ignored. The result uses the same per-URL records as ``capture_pages``.
    """
    source = Path(urls_file).expanduser()
    urls = _read_urls(source)
    if not urls:
        raise ValueError("网址清单中没有可用网址")

    return capture_pages(
        urls,
        output_dir,
        timeout=timeout,
        profile=profile,
        headed=headed,
    )


def _read_urls(source: Path) -> list[str]:
    urls: list[str] = []
    for line in source.read_text(encoding="utf-8").splitlines():
        url = line.strip()
        if url and not url.startswith("#"):
            urls.append(url)
    return urls
