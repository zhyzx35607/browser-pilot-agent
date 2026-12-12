"""Scan a page's form controls and optionally show an interactive field map."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

from ..browser_session import open_browser_session, save_browser_session
from .scanner import locate_field, scan_fields
from .view import show_form_map


def run_form_map(
    url: str | None = None,
    *,
    out: str | Path = "results/form-map.json",
    locate: str | None = None,
    interactive: bool = False,
    headed: bool = False,
    profile: str | Path | None = None,
    cdp_url: str | None = None,
) -> dict[str, Any]:
    """Scan the specified page or an already-open page in a CDP browser."""
    if cdp_url and profile:
        raise ValueError("--cdp-url 不能与 --profile 同时使用")
    if cdp_url and headed:
        raise ValueError("连接现有 Chromium 时不能使用 --headed")
    if not url and not cdp_url:
        raise ValueError("请提供网页地址，或使用 --cdp-url 连接已打开的 Chromium")

    output_path = Path(out).expanduser().resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as playwright:
        browser = None
        context = None
        if cdp_url:
            browser = playwright.chromium.connect_over_cdp(cdp_url)
            if not browser.contexts:
                raise ValueError("调试中的 Chromium 没有可用浏览器上下文")
            context = browser.contexts[0]
        else:
            context = open_browser_session(
                playwright, headed=headed or interactive, profile=profile
            )

        context_closed = False

        def mark_context_closed(_context: Any) -> None:
            nonlocal context_closed
            context_closed = True

        context.on("close", mark_context_closed)
        try:
            pages = context.pages
            page = next(
                (
                    candidate for candidate in pages
                    if candidate.url != "about:blank"
                    and candidate.evaluate("document.visibilityState === 'visible'")
                ),
                None,
            )
            if page is None:
                page = pages[-1] if pages else context.new_page()
            if url:
                response = page.goto(url, wait_until="domcontentloaded")
                if response is not None and response.status >= 400:
                    raise ValueError(f"网页返回 HTTP {response.status}")
            elif page.url == "about:blank":
                raise ValueError("已打开的 Chromium 当前标签页没有加载网页")

            fields = scan_fields(page)
            located = locate_field(page, locate) if locate else None
            if interactive:
                show_form_map(page, fields, profile=profile)

            result: dict[str, Any] = {
                "url": page.url,
                "title": page.title().strip() or "（无标题网页）",
                "fields": fields,
                "output": str(output_path),
            }
            if located is not None:
                result["located"] = located
            output_path.write_text(
                json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

            if interactive:
                if browser is None:
                    save_browser_session(context, profile=profile)
                page.wait_for_event("close", timeout=0)
            return result
        finally:
            if browser is not None:
                browser.close()
            elif context is not None and not context_closed:
                try:
                    save_browser_session(context, profile=profile)
                finally:
                    context.close()


__all__ = ["run_form_map"]
