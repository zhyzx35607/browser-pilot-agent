"""Read rendered anchors and check their destinations with the active session."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from urllib.parse import unquote, urldefrag, urlsplit

from playwright.sync_api import BrowserContext, Page
from playwright.sync_api import Error as PlaywrightError


LinkRow = dict[str, str]


def extract_links(page: Page) -> list[dict[str, str]]:
    """Return visible/rendered anchor metadata with URLs resolved by the browser."""
    return page.locator("a[href]:visible").evaluate_all(
        """anchors => anchors.map(anchor => ({
          href: anchor.href,
          text: (anchor.innerText || anchor.getAttribute('aria-label') ||
            anchor.getAttribute('title') || '').replace(/\\s+/g, ' ').trim(),
          raw_href: anchor.getAttribute('href') || ''
        }))"""
    )


def scan_page(
    page: Page,
    context: BrowserContext,
    source_url: str,
    *,
    anchor_page: Page,
    timeout_ms: int = 10_000,
    request_cache: dict[str, dict[str, str]] | None = None,
    anchor_cache: dict[str, dict[str, Any]] | None = None,
    on_progress: Callable[[str], None] | None = None,
) -> list[LinkRow]:
    """Inspect one loaded page's links, retaining source and visible link text."""
    cache = request_cache if request_cache is not None else {}
    checked_anchors = anchor_cache if anchor_cache is not None else {}
    source = page.url or source_url
    links = extract_links(page)
    rows: list[LinkRow] = []
    for link in links:
        target = link["href"].strip()
        row = {
            "source_url": source,
            "link_text": link["text"],
            "raw_href": link["raw_href"],
            "target_url": target,
            "final_url": "",
            "http_status": "",
            "status": "正常",
            "kind": "链接",
            "detail": "",
        }
        try:
            scheme = urlsplit(target).scheme.casefold()
            base_target, fragment = urldefrag(target)
        except ValueError:
            row.update(status="未检查", detail="链接地址格式无效")
            rows.append(row)
            continue
        if scheme in {"mailto", "tel", "javascript", "data", "blob"}:
            row.update(status="未检查", detail="非网页地址")
            rows.append(row)
            continue
        if scheme not in {"http", "https"}:
            row.update(status="未检查", detail="不支持的地址类型")
            rows.append(row)
            continue
        source_base, _ = urldefrag(source)
        if fragment and _same_page(base_target or source_base, source_base):
            row["kind"] = "锚点"
            if _anchor_exists(page, fragment):
                row["final_url"] = target
                row["detail"] = "同页锚点存在"
            else:
                row.update(
                    status="确认失效",
                    kind="错误锚点",
                    detail=f"来源页面中不存在锚点 #{unquote(fragment)}",
                )
            rows.append(row)
            continue

        if fragment:
            request_url = base_target or source_base
            checked = checked_anchors.get(target)
            if checked is None:
                if on_progress is not None:
                    on_progress(request_url)
                try:
                    response = anchor_page.goto(
                        target,
                        wait_until="domcontentloaded",
                        timeout=timeout_ms,
                    )
                    if response is None:
                        # A fragment-only navigation to a document already loaded
                        # in this page has no HTTP response; reload to verify it.
                        response = anchor_page.reload(
                            wait_until="domcontentloaded",
                            timeout=timeout_ms,
                        )
                    status_code = response.status if response is not None else 0
                    final_url = anchor_page.url
                    ids_and_names = anchor_page.evaluate(
                        """() => ({
                          ids: Array.from(document.querySelectorAll('[id]'), el => el.id),
                          names: Array.from(document.querySelectorAll('[name]'), el => el.getAttribute('name'))
                        })"""
                    ) if status_code < 400 else {"ids": [], "names": []}
                    status, detail = classify_http_status(status_code) if status_code else (
                        "网络不可达", "无法连接目标网页"
                    )
                    checked = {
                        "status": status,
                        "detail": detail,
                        "http_status": str(status_code) if status_code else "",
                        "final_url": final_url,
                        "anchors": set(ids_and_names["ids"]) | set(ids_and_names["names"]),
                    }
                except PlaywrightError as exc:
                    checked = {
                        "status": "网络不可达",
                        "detail": _network_detail(exc),
                        "http_status": "",
                        "final_url": "",
                        "anchors": set(),
                    }
                checked_anchors[target] = checked

            row.update({key: value for key, value in checked.items() if key != "anchors"})
            if row["status"] == "正常":
                _, final_fragment = urldefrag(row["final_url"])
                try:
                    decoded_fragment = unquote(final_fragment)
                except Exception:
                    decoded_fragment = final_fragment
                if not final_fragment or decoded_fragment in checked["anchors"]:
                    row["kind"] = "锚点"
                    row["detail"] = "目标页面锚点存在" if final_fragment else "目标页面未指定锚点"
                else:
                    row.update(
                        status="确认失效",
                        kind="错误锚点",
                        detail=f"最终目标页面中不存在锚点 #{decoded_fragment}",
                    )
                final_base, _ = urldefrag(row["final_url"])
                if final_base and final_base != request_url:
                    row["detail"] = f"{row['detail']}；已跳转至 {row['final_url']}"
            rows.append(row)
            continue

        request_url = base_target or target
        checked = cache.get(request_url)
        if checked is None:
            if on_progress is not None:
                on_progress(request_url)
            try:
                response = context.request.get(
                    request_url,
                    timeout=timeout_ms,
                    max_redirects=10,
                )
                status_code = response.status
                final_url = response.url
                status, detail = classify_http_status(status_code)
                checked = {
                    "status": status,
                    "detail": detail,
                    "http_status": str(status_code),
                    "final_url": final_url,
                }
            except PlaywrightError as exc:
                checked = {
                    "status": "网络不可达",
                    "detail": _network_detail(exc),
                    "http_status": "",
                    "final_url": "",
                }
            cache[request_url] = checked
        row.update(checked)
        if row["status"] == "正常" and row["final_url"] != request_url:
            row["detail"] = f"已跳转至 {row['final_url']}"
        rows.append(row)
    return rows


def classify_http_status(status_code: int) -> tuple[str, str]:
    """Map an HTTP response to the small set of user-facing outcomes."""
    if status_code in {401, 407}:
        return "需要登录", f"HTTP {status_code}，目标需要身份验证"
    if status_code in {403, 429}:
        return "请求受限", f"HTTP {status_code}，目标拒绝或限制了请求"
    if status_code >= 400:
        return "确认失效", f"HTTP {status_code}"
    return "正常", f"HTTP {status_code}"


def source_failure_row(source_url: str, status_code: int | None, error: Exception | None = None) -> LinkRow:
    """Represent an input page that could not be opened without stopping a batch."""
    if status_code is not None:
        status, detail = classify_http_status(status_code)
        http_status = str(status_code)
    else:
        status, detail, http_status = "网络不可达", _network_detail(error), ""
    return {
        "source_url": source_url,
        "link_text": "（来源页面）",
        "raw_href": "",
        "target_url": source_url,
        "final_url": "",
        "http_status": http_status,
        "status": status,
        "kind": "来源页面",
        "detail": detail,
    }


def _anchor_exists(page: Page, fragment: str) -> bool:
    try:
        decoded = unquote(fragment)
    except Exception:
        decoded = fragment
    return bool(
        page.evaluate(
            """fragment => !!document.getElementById(fragment) ||
              Array.from(document.getElementsByName(fragment)).length > 0""",
            decoded,
        )
    )


def _same_page(first: str, second: str) -> bool:
    return urldefrag(first)[0] == urldefrag(second)[0]


def _network_detail(error: Exception | None) -> str:
    if error is None:
        return "无法连接目标网页"
    message = " ".join(str(error).split())
    # Keep browser/OS paths out of the report while retaining useful network hints.
    if "Timeout" in message or "timeout" in message.casefold():
        return "请求超时，无法确认目标是否可达"
    for marker in ("net::", "Name or service not known", "Temporary failure"):
        index = message.find(marker)
        if index >= 0:
            return message[index : index + 120]
    return "无法连接目标网页"
