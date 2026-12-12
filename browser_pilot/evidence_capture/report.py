"""Write an offline, print-friendly index for captured web pages."""

from __future__ import annotations

import shutil
from html import escape
from pathlib import Path
from typing import Any


def render_evidence_report(pages: list[dict[str, Any]], output_path: str | Path) -> Path:
    """Write an HTML evidence index and copy available screenshots beside it.

    Each page may provide ``title``, ``url``, ``captured_at``, ``screenshot``
    and ``error`` fields. Screenshot values may be absolute paths or paths
    relative to the current working directory.
    """
    report_path = Path(output_path).expanduser().resolve()
    report_path.parent.mkdir(parents=True, exist_ok=True)
    image_dir = report_path.parent / "images"
    image_links = [
        _copy_screenshot(
            page.get("screenshot_path") or page.get("screenshot"), image_dir, index
        )
        for index, page in enumerate(pages, start=1)
    ]

    cards = "\n".join(
        _page_card(page, index, image_link)
        for index, (page, image_link) in enumerate(zip(pages, image_links), start=1)
    )
    successful = sum(link is not None for link in image_links)
    document = f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>网页截图证据包</title>
  <style>
    :root {{ color-scheme: light; font: 15px/1.55 system-ui, sans-serif; color: #172331; background: #eef2f6; }}
    body {{ max-width: 1120px; margin: 0 auto; padding: 30px; }}
    h1 {{ margin: 0 0 5px; font-size: 27px; }}
    .summary {{ margin: 0 0 22px; color: #526275; }}
    .evidence {{ margin: 18px 0; padding: 22px; border: 1px solid #d8e0e9; border-radius: 13px; background: #fff; box-shadow: 0 2px 8px #1d344410; break-inside: avoid; }}
    h2 {{ margin: 0 0 7px; font-size: 20px; }}
    .source {{ display: block; overflow-wrap: anywhere; word-break: break-all; margin-bottom: 8px; color: #1762ae; }}
    time {{ display: block; margin-bottom: 13px; font-size: 13px; color: #5f6d7b; }}
    figure {{ margin: 0; }}
    figcaption {{ margin-bottom: 7px; color: #526275; font-weight: 650; }}
    .thumbnail {{ display: block; width: 100%; height: auto; border: 1px solid #d7dfe8; }}
    .missing {{ margin: 8px 0 0; color: #a32929; background: #fff1f1; padding: 10px 12px; border-radius: 7px; }}
    @media (max-width: 680px) {{ body {{ padding: 14px; }} .evidence {{ padding: 15px; }} }}
    @media print {{
      :root {{ background: #fff; }}
      body {{ max-width: none; padding: 0; color: #111; }}
      .summary {{ margin-bottom: 14px; }}
      .evidence {{ margin: 0 0 16px; padding: 0 0 14px; border: 0; border-bottom: 1px solid #bbb; border-radius: 0; box-shadow: none; break-inside: avoid; }}
      a {{ color: #111; text-decoration: none; }}
      .thumbnail {{ max-height: 205mm; object-fit: contain; object-position: top left; }}
    }}
  </style>
</head>
<body>
  <h1>网页截图证据包</h1>
  <p class="summary">共 {len(pages)} 个页面，成功保存 {successful} 张截图。每项包含页面标题、原网址和采集时间。</p>
  <main>{cards or '<p>没有可显示的网页。</p>'}</main>
</body>
</html>
"""
    report_path.write_text(document, encoding="utf-8")
    return report_path


def export_evidence_pdf(report_path: str | Path, pdf_path: str | Path) -> Path:
    """Print an evidence HTML report to PDF with Playwright Chromium."""
    from playwright.sync_api import sync_playwright

    source = Path(report_path).expanduser().resolve()
    destination = Path(pdf_path).expanduser().resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.goto(source.as_uri(), wait_until="load")
            page.emulate_media(media="print")
            page.pdf(
                path=str(destination),
                format="A4",
                print_background=True,
                prefer_css_page_size=True,
                margin={"top": "10mm", "right": "10mm", "bottom": "10mm", "left": "10mm"},
            )
        finally:
            browser.close()
    return destination


def _copy_screenshot(value: object, image_dir: Path, index: int) -> str | None:
    if not value:
        return None
    source = Path(str(value)).expanduser().resolve()
    if not source.is_file():
        return None

    image_dir.mkdir(parents=True, exist_ok=True)
    suffix = source.suffix.lower() or ".png"
    filename = f"{index:04d}{suffix}"
    destination = image_dir / filename
    if source != destination.resolve():
        shutil.copy2(source, destination)
    return f"images/{filename}"


def _page_card(page: dict[str, Any], index: int, image_link: str | None) -> str:
    title = escape(str(page.get("title") or "（网页未提供标题）"))
    url = str(page.get("url") or "")
    safe_url = escape(url, quote=True)
    captured_at = str(page.get("captured_at") or "")
    safe_time = escape(captured_at, quote=True)
    image = ""
    if image_link:
        safe_image = escape(image_link, quote=True)
        image = f"""<figure>
  <figcaption>截图 {index} · <a href="{safe_image}">打开原图</a></figcaption>
  <a href="{safe_image}" target="_blank"><img class="thumbnail" src="{safe_image}" alt="{escape(title, quote=True)} 的页面截图"></a>
</figure>"""
    else:
        error = escape(str(page.get("error") or "截图文件不可用"))
        image = f'<p class="missing">截图未保存：{error}</p>'
    return f"""<article class="evidence">
  <h2>{index}. {title}</h2>
  <a class="source" href="{safe_url}" target="_blank">{escape(url)}</a>
  <time datetime="{safe_time}">采集时间：{escape(captured_at) or "未知"}</time>
  {image}
</article>"""
