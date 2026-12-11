"""Write an offline screenshot gallery with relative links to original images."""

from __future__ import annotations

from html import escape
from pathlib import Path
from typing import Any

from ..screenshot_compare.studio import render_comparison_picker


def write_gallery(pages: list[dict[str, Any]], path: str | Path) -> Path:
    report = Path(path).resolve()
    report.parent.mkdir(parents=True, exist_ok=True)
    cards = "\n".join(_page_card(page) for page in pages)
    successful = sum(
        1 for page in pages for viewport in page["viewports"] if viewport["ok"]
    )
    failed = len(pages) * 2 - successful
    document = f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>网页截图画廊</title>
  <style>
    :root {{ color-scheme: light; font: 15px/1.55 system-ui, sans-serif; color: #172331; background: #eef2f6; }}
    body {{ max-width: 1440px; margin: 0 auto; padding: 30px; }}
    h1 {{ margin: 0 0 5px; font-size: 27px; }}
    .summary {{ margin: 0 0 22px; color: #526275; }}
    .page-card {{ margin: 18px 0; padding: 22px; border: 1px solid #d8e0e9; border-radius: 13px; background: #fff; box-shadow: 0 2px 8px #1d344410; }}
    h2 {{ margin: 0 0 7px; font-size: 20px; }}
    .source-url {{ display: block; overflow-wrap: anywhere; margin-bottom: 17px; color: #1762ae; }}
    .viewports {{ display: grid; grid-template-columns: minmax(0, 2fr) minmax(230px, 1fr); gap: 18px; align-items: start; }}
    figure {{ min-width: 0; margin: 0; }} figcaption {{ margin: 0 0 6px; font-weight: 650; }}
    time {{ display: block; margin-bottom: 9px; font-size: 13px; color: #5f6d7b; }}
    .original {{ display: block; }}
    .original img {{ display: block; width: 100%; height: auto; border: 1px solid #d7dfe8; }}
    .viewport-mobile .original {{ width: min(100%, 390px); }}
    .error {{ margin: 0; color: #a32929; background: #fff1f1; padding: 10px 12px; border-radius: 7px; }}
    details {{ margin-top: 7px; color: #526275; overflow-wrap: anywhere; }}
    @media (max-width: 680px) {{ body {{ padding: 14px; }} .page-card {{ padding: 15px; }} .viewports {{ grid-template-columns: 1fr; }} }}
  </style>
</head>
<body>
  <h1>网页截图画廊</h1>
  <p class="summary">{len(pages)} 个页面 · {successful} 张截图 · {failed} 次失败。点击截图查看原图。</p>
  {render_comparison_picker()}
  {cards}
</body>
</html>
"""
    report.write_text(document, encoding="utf-8")
    return report


def _page_card(page: dict[str, Any]) -> str:
    title = escape(page["title"] or "（网页打开失败）")
    url = escape(page["url"], quote=True)
    viewports = "\n".join(
        _viewport_figure(page["url"], result) for result in page["viewports"]
    )
    return f"""<article class="page-card">
  <h2>{title}</h2>
  <a class="source-url" href="{url}">{url}</a>
  <div class="viewports">{viewports}</div>
</article>"""


def _viewport_figure(url: str, viewport: dict[str, Any]) -> str:
    name = viewport["name"]
    label = "桌面版" if name == "desktop" else "手机版"
    width, height = viewport["viewport"]
    timestamp = escape(viewport["captured_at"], quote=True)
    classes = "viewport-mobile" if name == "mobile" else "viewport-desktop"
    if not viewport["ok"]:
        error = escape(viewport["error"])
        detail = viewport["detail"]
        details = (
            f"<details><summary>浏览器错误详情</summary><code>{escape(detail)}</code></details>"
            if detail
            else ""
        )
        content = f"<p class=\"error\">无法拍摄此页面：{error}</p>{details}"
    else:
        image = escape(f"images/{viewport['screenshot']}", quote=True)
        alt = escape(f"{url} 的{label}全页截图", quote=True)
        content = f"<a class=\"original\" href=\"{image}\" target=\"_blank\"><img src=\"{image}\" alt=\"{alt}\" loading=\"lazy\"></a>"
    return f"""<figure class="{classes}" data-viewport="{name}">
  <figcaption>{label} · {width} × {height}</figcaption>
  <time datetime="{timestamp}">{escape(viewport['captured_at'])}</time>
  {content}
</figure>"""
