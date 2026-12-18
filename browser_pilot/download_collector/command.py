"""Preview and save downloadable links from the current browser session."""

from __future__ import annotations

import csv
import fnmatch
import re
from email.message import Message
from pathlib import Path, PurePosixPath
from typing import Any, Iterable
from urllib.parse import unquote, unquote_plus, urlparse, urlsplit, urlunsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import BrowserContext, Page, sync_playwright

from ..browser_session import open_browser_session, save_browser_session

_FILE_EXTENSIONS = {
    ".7z", ".avi", ".csv", ".doc", ".docx", ".gz", ".jpeg", ".jpg",
    ".json", ".mp3", ".mp4", ".odt", ".ods", ".pdf", ".png", ".ppt",
    ".pptx", ".rtf", ".svg", ".tar", ".txt", ".xls", ".xlsx", ".xml",
    ".zip",
}
_MANIFEST_FIELDS = (
    "status", "filename", "saved_path", "source_url", "source_page", "bytes", "error"
)
_URL_PATTERN = re.compile(r"(?i)\b[a-z][a-z0-9+.-]*://[^\s<>\"'`]+")
_SENSITIVE_QUERY_KEYS = {
    "accesskey", "apikey", "auth", "authorization", "clientassertion", "code",
    "credential", "key", "jwt", "password", "passwd", "secret", "session",
    "sig", "signature", "state", "token",
}


def run_downloads(
    url: str,
    *,
    out: str | Path = "downloads",
    profile: str | Path | None = None,
    selection: str | None = None,
    filename_pattern: str | None = None,
    preview: bool = False,
    headed: bool = False,
) -> dict[str, Any]:
    """Preview page attachments or save selected files with the persistent profile."""
    output_dir = Path(out).expanduser().resolve()
    with sync_playwright() as playwright:
        context = open_browser_session(playwright, headed=headed, profile=profile)
        try:
            page = context.pages[0] if context.pages else context.new_page()
            try:
                page.goto(url, wait_until="domcontentloaded")
            except PlaywrightError as exc:
                raise ValueError(_redact_text(str(exc))) from exc
            if headed:
                try:
                    input("Sign in or navigate in Chromium, then press Enter to list files: ")
                except EOFError:
                    pass
            source_page = page.url
            links = _discover_links(page)
            _print_links(links)

            if preview:
                print("Preview only; no files downloaded.")
                return {"links": _redact_links(links), "downloaded": [], "failed": [], "manifest": None}

            if selection is None and filename_pattern is None:
                try:
                    selection = input(
                        "Select numbers separated by commas (or 'all'; Enter to cancel): "
                    )
                except EOFError:
                    selection = ""
            chosen = select_links(links, selection, filename_pattern)
            if not chosen:
                print("No files selected; nothing downloaded.")
                return {"links": _redact_links(links), "downloaded": [], "failed": [], "manifest": None}

            output_dir.mkdir(parents=True, exist_ok=True)
            downloaded: list[dict[str, Any]] = []
            failed: list[dict[str, Any]] = []
            manifest_rows: list[dict[str, Any]] = []
            for link in chosen:
                try:
                    result = _download_link(context, page, source_page, link, output_dir)
                    downloaded.append(result)
                    manifest_rows.append({
                        "status": "completed",
                        "filename": result["filename"],
                        "saved_path": result["path"],
                        "source_url": link["url"],
                        "source_page": source_page,
                        "bytes": result["size"],
                        "error": "",
                    })
                    print(
                        f"Saved {result['filename']} ({result['size']} bytes) "
                        f"from {_redact_text(source_page)}: {result['path']}"
                    )
                except (OSError, PlaywrightError, ValueError) as exc:
                    safe_error = _redact_text(str(exc))
                    failure = {"link": _redact_link(link), "error": safe_error}
                    failed.append(failure)
                    manifest_rows.append({
                        "status": "failed",
                        "filename": link["filename"],
                        "saved_path": "",
                        "source_url": link["url"],
                        "source_page": source_page,
                        "bytes": "",
                        "error": safe_error,
                    })
                    safe_label = _redact_text(link["filename"] or link["label"] or link["url"])
                    print(f"Failed {safe_label}: {safe_error}")

            manifest = output_dir / "manifest.csv"
            write_manifest(manifest, manifest_rows)
            print(f"Manifest: {manifest}")
            print(f"Download summary: {len(downloaded)} completed, {len(failed)} failed.")
            return {
                "links": _redact_links(links),
                "downloaded": downloaded,
                "failed": failed,
                "manifest": manifest,
            }
        finally:
            try:
                save_browser_session(context, profile=profile)
            finally:
                context.close()


def select_links(
    links: list[dict[str, Any]],
    selection: str | None = None,
    filename_pattern: str | None = None,
) -> list[dict[str, Any]]:
    """Select candidate links by displayed number or case-insensitive glob pattern."""
    if selection and filename_pattern:
        raise ValueError("choose either numbered links or a filename pattern")
    if filename_pattern is not None:
        pattern = filename_pattern.casefold()
        selected = [
            link for link in links
            if any(
                fnmatch.fnmatchcase(str(value).casefold(), pattern)
                for value in (link.get("filename", ""), link.get("label", ""), _url_filename(link["url"]))
                if value
            )
        ]
        if not selected:
            raise ValueError(f"no downloadable links match filename pattern {filename_pattern!r}")
        return selected

    if selection is None or not selection.strip():
        return []
    selection = selection.strip()
    if selection.casefold() == "all":
        return links

    numbers: list[int] = []
    for item in selection.split(","):
        item = item.strip()
        if not item.isdigit():
            raise ValueError(f"invalid selection {item!r}; use comma-separated link numbers")
        number = int(item)
        if number < 1 or number > len(links):
            raise ValueError(f"selection {number} is outside the available range 1-{len(links)}")
        if number not in numbers:
            numbers.append(number)
    return [links[number - 1] for number in numbers]


def unique_filename(directory: str | Path, suggested_name: str) -> Path:
    """Return a safe path that will not replace a file already in the directory."""
    output_dir = Path(directory)
    name = unquote(suggested_name).replace("\\", "/")
    name = PurePosixPath(name).name
    name = re.sub(r'[\x00-\x1f<>:"|?*]', "_", name).strip(" .") or "download.bin"
    candidate = output_dir / name
    stem, suffix = candidate.stem, candidate.suffix
    index = 2
    while candidate.exists():
        candidate = output_dir / f"{stem}_{index}{suffix}"
        index += 1
    return candidate


def write_manifest(path: str | Path, rows: Iterable[dict[str, Any]]) -> Path:
    """Write completed and failed download records to a readable CSV file."""
    manifest = Path(path).expanduser().resolve()
    manifest.parent.mkdir(parents=True, exist_ok=True)
    with manifest.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=_MANIFEST_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(_redact_manifest_row(row) for row in rows)
    return manifest


def _discover_links(page: Page) -> list[dict[str, Any]]:
    anchors = page.locator("a[href]").evaluate_all(
        """anchors => anchors.map((anchor, index) => ({
          selector: 'a[href]',
          index,
          url: anchor.href,
          label: (anchor.innerText || anchor.textContent || anchor.getAttribute('aria-label') || '').trim().replace(/\\s+/g, ' '),
          download: anchor.getAttribute('download') || '',
          type: anchor.getAttribute('type') || '',
          title: anchor.getAttribute('title') || ''
        }))"""
    )
    buttons = page.locator("button[data-download-url]").evaluate_all(
        """buttons => buttons.map((button, index) => ({
          selector: 'button[data-download-url]',
          index,
          url: new URL(button.getAttribute('data-download-url'), document.baseURI).href,
          label: (button.innerText || button.textContent || button.getAttribute('aria-label') || '').trim().replace(/\\s+/g, ' '),
          download: button.getAttribute('data-filename') || '',
          type: button.getAttribute('data-type') || '',
          title: button.getAttribute('title') || ''
        }))"""
    )
    links: list[dict[str, Any]] = []
    for anchor in [*anchors, *buttons]:
        filename = anchor["download"] or _url_filename(anchor["url"])
        extension = Path(filename).suffix.casefold()
        details = " ".join((anchor["label"], anchor["title"], anchor["download"], anchor["type"])).casefold()
        is_file = (
            extension in _FILE_EXTENSIONS
            or bool(anchor["download"])
            or anchor["type"].casefold().startswith(("application/", "text/csv"))
            or any(word in details for word in ("download", "attachment", "report", "invoice"))
        )
        if is_file:
            links.append({**anchor, "filename": filename})
    return links


def _print_links(links: list[dict[str, Any]]) -> None:
    if not links:
        print("No downloadable links found.")
        return
    print(f"Found {len(links)} downloadable link(s):")
    for number, link in enumerate(links, start=1):
        label = _redact_text(link["label"] or link["filename"] or "(untitled link)")
        print(f"  {number}. {label} — {_redact_text(link['url'])}")


def _download_link(
    context: BrowserContext, page: Page, source_page: str,
    link: dict[str, Any], output_dir: Path,
) -> dict[str, Any]:
    response = None
    direct_error = ""
    if urlparse(link["url"]).scheme in {"http", "https"}:
        try:
            response = context.request.get(link["url"], timeout=30_000)
        except PlaywrightError as exc:
            direct_error = str(exc)
        if response is not None:
            if response.status < 200 or response.status >= 400:
                direct_error = f"HTTP {response.status}"
        try:
            if response is not None and not direct_error:
                headers = response.headers
                content_type = headers.get("content-type", "").split(";", 1)[0].casefold()
                disposition = headers.get("content-disposition", "")
                response_filename = _response_filename(disposition)
                is_file = bool(disposition) or (
                    content_type.startswith("application/") and content_type != "application/xhtml+xml"
                ) or bool(link["download"]) or content_type in {
                    "text/csv", "image/jpeg", "image/png", "audio/mpeg", "video/mp4",
                }
                response_suffix = Path(urlparse(response.url).path).suffix.casefold()
                if response_suffix in _FILE_EXTENSIONS and content_type not in {
                    "text/html", "application/xhtml+xml",
                }:
                    is_file = True
                if is_file:
                    filename = response_filename or link["download"] or _url_filename(response.url) or link["filename"]
                    path = unique_filename(output_dir, filename)
                    body = response.body()
                    path.write_bytes(body)
                    return {"filename": path.name, "path": str(path), "size": len(body)}
        finally:
            if response is not None:
                response.dispose()

    # A page may expose an app route whose click starts a browser download event.
    page.goto(source_page, wait_until="domcontentloaded")
    try:
        with page.expect_download(timeout=15_000) as download_event:
            page.locator(link["selector"]).nth(link["index"]).click()
        download = download_event.value
        path = unique_filename(output_dir, download.suggested_filename)
        download.save_as(str(path))
        return {"filename": path.name, "path": str(path), "size": path.stat().st_size}
    except PlaywrightError as exc:
        detail = f" ({direct_error})" if direct_error else ""
        raise ValueError(
            f"link did not return a file or start a browser download{detail}: {exc}"
        ) from exc


def _response_filename(disposition: str) -> str | None:
    if not disposition:
        return None
    header = Message()
    header["content-disposition"] = disposition
    filename = header.get_filename()
    return unquote(str(filename)) if filename else None


def _url_filename(url: str) -> str:
    return unquote(Path(urlparse(url).path).name)


def _redact_links(links: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [_redact_link(link) for link in links]


def _redact_link(link: dict[str, Any]) -> dict[str, Any]:
    return {
        key: _redact_text(value) if isinstance(value, str) else value
        for key, value in link.items()
    }


def _redact_manifest_row(row: dict[str, Any]) -> dict[str, Any]:
    safe_row = dict(row)
    for field in ("source_url", "source_page", "error"):
        value = safe_row.get(field)
        if isinstance(value, str):
            safe_row[field] = _redact_text(value)
    return safe_row


def _redact_text(value: str) -> str:
    def redact_match(match: re.Match[str]) -> str:
        candidate = match.group(0)
        trailing = ""
        while candidate.endswith((".", ",", ";", ":", "!", "?")):
            candidate, suffix = candidate[:-1], candidate[-1]
            trailing = suffix + trailing
        while candidate.endswith(")") and candidate.count(")") > candidate.count("("):
            candidate, suffix = candidate[:-1], candidate[-1]
            trailing = suffix + trailing
        return _redact_url(candidate) + trailing

    return _URL_PATTERN.sub(redact_match, value)


def _redact_url(value: str) -> str:
    try:
        parsed = urlsplit(value)
    except ValueError:
        return value
    if not parsed.scheme or not parsed.netloc:
        return value

    netloc = parsed.netloc
    if "@" in netloc:
        netloc = f"REDACTED@{netloc.rsplit('@', 1)[1]}"

    query = _redact_parameter_list(parsed.query)
    fragment = _redact_parameter_list(parsed.fragment)
    return urlunsplit((parsed.scheme, netloc, parsed.path, query, fragment))


def _redact_parameter_list(parameters: str) -> str:
    parts = []
    for part in parameters.split("&"):
        key, separator, _ = part.partition("=")
        prefix = ""
        parameter_key = key
        if "?" in parameter_key:
            prefix, parameter_key = parameter_key.rsplit("?", 1)
            prefix += "?"
        if separator and _is_sensitive_query_key(unquote_plus(parameter_key)):
            part = f"{prefix}{parameter_key}=REDACTED"
        parts.append(part)
    return "&".join(parts)


def _is_sensitive_query_key(key: str) -> bool:
    normalized = re.sub(r"[^a-z0-9]", "", key.casefold())
    return normalized in _SENSITIVE_QUERY_KEYS or any(
        marker in normalized
        for marker in (
            "token", "secret", "password", "passwd", "authorization", "credential",
            "signature", "session", "apikey", "accesskey", "privatekey", "authkey",
        )
    )
