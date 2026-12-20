"""Preview and download file links using saved browser session state."""

from __future__ import annotations

import json
import os
import re
from email.message import Message
from pathlib import Path, PurePosixPath
from time import monotonic
from typing import Any
from urllib.parse import unquote, urlparse

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, sync_playwright

from ..download_collector.command import _redact_text

_FILE_EXTENSIONS = {
    ".7z", ".avi", ".csv", ".doc", ".docx", ".gz", ".jpeg", ".jpg",
    ".json", ".mp3", ".mp4", ".odt", ".ods", ".pdf", ".png", ".ppt",
    ".pptx", ".rtf", ".svg", ".tar", ".txt", ".xls", ".xlsx", ".xml",
    ".zip",
}
_MANIFEST_FILENAME = "download-manifest.json"


def run_linked_downloads(
    url: str,
    *,
    out: str | Path = "downloads",
    profile: str | Path | None = None,
    name_filter: str | None = None,
    type_filter: str | None = None,
    selection: str | None = None,
    preview: bool = False,
    headed: bool = False,
) -> dict[str, Any]:
    """Show matching links and save selected files from the current browser session."""
    output_dir = Path(out).expanduser().resolve()
    configured_profile = profile or os.environ.get("BROWSER_PILOT_PROFILE")
    profile_dir = Path(configured_profile).expanduser() if configured_profile else (
        Path.home() / ".local" / "share" / "browser-pilot" / "chromium-profile"
    )
    profile_dir = profile_dir.resolve()
    profile_dir.mkdir(parents=True, exist_ok=True)
    state_file = profile_dir / "storage-state.json"

    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            str(profile_dir), headless=not headed, accept_downloads=True
        )
        try:
            if state_file.is_file():
                saved_state = json.loads(state_file.read_text(encoding="utf-8"))
                if saved_state.get("cookies"):
                    context.add_cookies(saved_state["cookies"])
            page = context.pages[0] if context.pages else context.new_page()
            try:
                page.goto(url, wait_until="domcontentloaded")
            except PlaywrightError as exc:
                raise ValueError(f"页面加载失败：{_redact_text(str(exc))}") from None
            links = _discover_links(page)
            links = _filter_links(links, name_filter, type_filter)
            _print_links(links)

            if preview:
                print("仅预览；未下载任何文件，也未创建下载目录。")
                return {"links": _redact_links(links), "downloaded": [], "failed": []}

            chosen = _select_links(links, selection)
            if not chosen:
                print("未选择文件；未下载任何内容。")
                return {"links": _redact_links(links), "downloaded": [], "failed": []}

            print(f"已选择 {len(chosen)} 个文件，开始下载。")
            output_dir.mkdir(parents=True, exist_ok=True)
            downloaded: list[dict[str, Any]] = []
            failed: list[dict[str, Any]] = []
            results: list[dict[str, Any]] = []
            for link in chosen:
                try:
                    result = _download_link(context, page, url, link, output_dir)
                    downloaded.append(result)
                    results.append(
                        {
                            "source_page": _redact_text(url),
                            "attachment_url": _redact_text(link["target"]),
                            "path": result["path"],
                            "status": "success",
                            "error": "",
                        }
                    )
                    print(f"已保存 {result['filename']}（{result['size']} 字节）")
                except (OSError, PlaywrightError, ValueError) as exc:
                    safe_error = _redact_text(str(exc))
                    failed.append({"link": _redact_link(link), "error": safe_error})
                    label = _redact_text(link["text"] or link["target"])
                    results.append(
                        {
                            "source_page": _redact_text(url),
                            "attachment_url": _redact_text(link["target"]),
                            "path": "",
                            "status": "failure",
                            "error": safe_error,
                        }
                    )
                    print(f"下载失败：{label}；原因：{safe_error}")

            summary = "部分下载失败" if failed else "下载完成"
            print(f"{summary}：成功 {len(downloaded)} 个，失败 {len(failed)} 个。")
            manifest_path = _unique_path(output_dir, _MANIFEST_FILENAME)
            manifest_path.write_text(
                json.dumps({"results": results}, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            print(f"结果清单：{manifest_path}")
            return {
                "links": _redact_links(links),
                "downloaded": downloaded,
                "failed": failed,
                "manifest": str(manifest_path),
                "results": results,
            }
        finally:
            try:
                context.storage_state(path=str(state_file))
                state_file.chmod(0o600)
            finally:
                context.close()


def _discover_links(page: Page) -> list[dict[str, Any]]:
    anchors = page.locator("a[href]").evaluate_all(
        """anchors => anchors.map((anchor, index) => ({
          index,
          target: anchor.href,
          text: (anchor.innerText || anchor.textContent || '').trim().replace(/\\s+/g, ' '),
          download: anchor.getAttribute('download') || '',
          type: anchor.getAttribute('type') || '',
          title: anchor.getAttribute('title') || '',
        }))"""
    )
    links = []
    for anchor in anchors:
        path = urlparse(anchor["target"]).path.lower()
        ext = Path(path).suffix.lower()
        details = " ".join((anchor["text"], anchor["title"], anchor["download"], anchor["type"])).lower()
        looks_like_file = (
            ext in _FILE_EXTENSIONS
            or bool(anchor["download"])
            or anchor["type"].lower().startswith(("application/", "text/csv"))
            or any(word in details for word in ("download", "attachment", "report", "invoice"))
        )
        if looks_like_file:
            links.append(anchor)
    return links


def _filter_links(
    links: list[dict[str, Any]], name_filter: str | None, type_filter: str | None
) -> list[dict[str, Any]]:
    filtered = links
    if name_filter:
        needle = name_filter.casefold()
        filtered = [
            link for link in filtered
            if needle in link["text"].casefold()
            or needle in Path(urlparse(link["target"]).path).name.casefold()
            or needle in link["download"].casefold()
        ]
    if type_filter:
        extension = type_filter.strip().lower()
        if not extension.startswith("."):
            extension = "." + extension
        filtered = [
            link for link in filtered
            if Path(urlparse(link["target"]).path).suffix.lower() == extension
            or link["download"].lower().endswith(extension)
            or extension[1:] in link["type"].lower().split("/")[-1]
            or extension[1:] in link["text"].casefold()
        ]
    return filtered


def _print_links(links: list[dict[str, Any]]) -> None:
    if not links:
        print("没有找到匹配的文件链接。")
        return
    print(f"找到 {len(links)} 个匹配的文件链接：")
    for number, link in enumerate(links, start=1):
        label = _redact_text(link["text"] or link["download"] or "(未命名链接)")
        print(f"  {number}. {label} — {_redact_text(link['target'])}")


def _redact_link(link: dict[str, Any]) -> dict[str, Any]:
    return {
        key: _redact_text(value) if isinstance(value, str) else value
        for key, value in link.items()
    }


def _redact_links(links: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [_redact_link(link) for link in links]


def _select_links(links: list[dict[str, Any]], selection: str | None) -> list[dict[str, Any]]:
    if not links:
        return []
    if selection is None:
        try:
            selection = input("请输入文件编号（逗号分隔，或输入 all 全选；直接回车取消）：")
        except EOFError:
            selection = ""
    selection = selection.strip()
    if not selection:
        return []
    if selection.casefold() == "all":
        return links

    selected_numbers: list[int] = []
    for item in selection.split(","):
        item = item.strip()
        if not item.isdigit():
            raise ValueError(f"选择无效：{item!r}；请使用逗号分隔的文件编号")
        number = int(item)
        if number < 1 or number > len(links):
            raise ValueError(f"选择编号 {number} 超出可用范围 1-{len(links)}")
        if number not in selected_numbers:
            selected_numbers.append(number)
    return [links[number - 1] for number in selected_numbers]


def _download_link(
    context: Any, page: Page, source_url: str, link: dict[str, Any], output_dir: Path
) -> dict[str, Any]:
    page.goto(source_url, wait_until="domcontentloaded")
    downloads: list[Any] = []
    responses: list[Any] = []

    def on_download(download: Any) -> None:
        downloads.append(download)

    def on_response(response: Any) -> None:
        responses.append(response)

    page.on("download", on_download)
    page.on("response", on_response)
    try:
        deadline = monotonic() + 15
        page.locator("a[href]").nth(link["index"]).click(timeout=15_000)
        forced_download = False
        while not downloads:
            response = next(
                (
                    candidate for candidate in reversed(responses)
                    if candidate.url == link["target"].split("#", 1)[0]
                    or (
                        candidate.request.is_navigation_request()
                        and candidate.frame == page.main_frame
                    )
                ),
                None,
            )
            if response is not None:
                if response.status < 200 or response.status >= 400:
                    raise ValueError(f"HTTP 状态码 {response.status}")
                headers = response.headers
                content_type = headers.get("content-type", "").split(";", 1)[0].lower()
                disposition = headers.get("content-disposition", "")
                path_suffix = Path(urlparse(response.url).path).suffix.lower()
                is_file = bool(disposition) or (
                    content_type not in {"text/html", "application/xhtml+xml"}
                    and (content_type != "text/plain" or path_suffix in _FILE_EXTENSIONS)
                )
                if (
                    is_file
                    and response.status < 300
                    and response.request.is_navigation_request()
                    and disposition.split(";", 1)[0].strip().lower() != "attachment"
                    and not forced_download
                ):
                    page.wait_for_load_state("domcontentloaded", timeout=15_000)
                    if not downloads:
                        filename = (
                            _response_filename(disposition)
                            or link["download"]
                            or Path(urlparse(response.url).path).name
                            or "download.bin"
                        )
                        page.evaluate(
                            """({target, filename}) => {
                              const anchor = document.createElement('a');
                              anchor.href = target;
                              anchor.download = filename;
                              anchor.click();
                            }""",
                            {"target": response.url, "filename": filename},
                        )
                    forced_download = True
            if monotonic() >= deadline and not downloads:
                raise ValueError("链接未返回文件或未启动浏览器下载")
            if not downloads:
                page.wait_for_timeout(50)
        download = downloads[0]
        path = _unique_path(output_dir, download.suggested_filename)
        download.save_as(str(path))
        return {"filename": path.name, "path": str(path), "size": path.stat().st_size}
    except PlaywrightError as exc:
        if urlparse(link["target"]).scheme in {"http", "https"}:
            try:
                response = context.request.get(link["target"], timeout=15_000)
            except PlaywrightError:
                response = None
            if response is not None:
                try:
                    if response.status < 200 or response.status >= 400:
                        raise ValueError(f"HTTP 状态码 {response.status}") from exc
                finally:
                    response.dispose()
        raise ValueError(f"链接未返回文件或未启动浏览器下载：{exc}") from exc
    finally:
        page.remove_listener("download", on_download)
        page.remove_listener("response", on_response)


def _response_filename(disposition: str) -> str | None:
    if not disposition:
        return None
    header = Message()
    header["content-disposition"] = disposition
    filename = header.get_filename()
    return unquote(str(filename)) if filename else None


def _unique_path(output_dir: Path, filename: str) -> Path:
    name = unquote(filename).replace("\\", "/")
    name = PurePosixPath(name).name
    name = re.sub(r"[\x00-\x1f<>:\"|?*]", "_", name).strip(" .")
    if not name:
        name = "download.bin"
    path = output_dir / name
    stem, suffix = path.stem, path.suffix
    number = 2
    while path.exists() or path.is_symlink():
        path = output_dir / f"{stem}_{number}{suffix}"
        number += 1
    return path
