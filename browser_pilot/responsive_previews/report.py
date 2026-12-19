"""生成带本地截图的中文离线预览册。"""

from __future__ import annotations

from html import escape
from importlib.resources import files
from pathlib import Path
from typing import Any
from urllib.parse import quote


def write_preview_book(
    pages: list[dict[str, Any]], path: str | Path, *, full_page: bool
) -> Path:
    """将页面导航、视口对照和所需样式脚本写入一个 HTML 文件。"""
    report = Path(path).expanduser().resolve()
    report.parent.mkdir(parents=True, exist_ok=True)
    assets = files("browser_pilot").joinpath("responsive_preview_assets")
    stylesheet = assets.joinpath("book.css").read_text(encoding="utf-8")
    script = assets.joinpath("book.js").read_text(encoding="utf-8")
    successful = sum(result["ok"] for page in pages for result in page["viewports"])
    failed = sum(not result["ok"] for page in pages for result in page["viewports"])
    navigation = "\n".join(_page_tab(page, index) for index, page in enumerate(pages))
    panels = "\n".join(_page_panel(page, index) for index, page in enumerate(pages))
    capture_mode = "整页截图" if full_page else "首屏截图"
    document = f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>响应式网页预览册 · Browser Pilot</title>
  <style>{stylesheet}</style>
</head>
<body>
  <header class="book-header">
    <div><p class="product-name">Browser Pilot</p><h1>响应式网页预览册</h1></div>
    <p class="summary">{len(pages)} 个页面 · {successful} 张截图 · {failed} 次失败<br>{capture_mode}</p>
  </header>
  <div class="book-layout">
    <nav class="page-navigation" aria-label="页面切换">
      <div class="page-tabs" role="tablist" aria-label="已采集页面">{navigation}</div>
    </nav>
    <main>{panels}</main>
  </div>
  <script>{script}</script>
</body>
</html>
"""
    report.write_text(document, encoding="utf-8")
    return report


def _page_tab(page: dict[str, Any], index: int) -> str:
    title = escape(page["title"] or page["url"])
    failed = sum(not result["ok"] for result in page["viewports"])
    status = f'<span class="tab-error">{failed} 次失败</span>' if failed else ""
    selected = "true" if index == 0 else "false"
    tab_index = "0" if index == 0 else "-1"
    return f"""<button class="page-tab" id="tab-{index}" data-page="{index}" role="tab"
      aria-controls="page-{index}" aria-selected="{selected}" tabindex="{tab_index}">
      <span class="tab-title">{title}</span>{status}
    </button>"""


def _page_panel(page: dict[str, Any], index: int) -> str:
    title = escape(page["title"] or "页面采集失败")
    url = escape(page["url"], quote=True)
    if page["url"].lower().startswith(("http://", "https://")):
        source = f'<a class="source-url" href="{url}" target="_blank" rel="noopener noreferrer">{url}</a>'
    else:
        source = f'<span class="source-url">{url}</span>'
    viewports = "\n".join(_viewport(result) for result in page["viewports"])
    hidden = " hidden" if index else ""
    return f"""<article class="page-panel" id="page-{index}" data-page="{index}"
      role="tabpanel" aria-labelledby="tab-{index}" tabindex="0"{hidden}>
      <header class="page-heading"><h2>{title}</h2>{source}</header>
      <div class="viewports">{viewports}</div>
    </article>"""


def _viewport(result: dict[str, Any]) -> str:
    name = escape(result["name"], quote=True)
    label = escape(result["label"])
    width, height = result["viewport"]
    dimensions = f"{escape(str(width))} × {escape(str(height))}"
    timestamp = escape(result["captured_at"], quote=True)
    if result["ok"]:
        image = escape(quote(f"images/{result['screenshot']}"), quote=True)
        image_width, image_height = result["image_size"]
        content = f"""<a class="original" href="{image}" target="_blank" rel="noopener">
          <img src="{image}" alt="{label}网页截图" width="{image_width}" height="{image_height}">
          <span class="image-action">打开原图 · {image_width} × {image_height}</span>
        </a>"""
    else:
        detail = (
            f'<details><summary>浏览器错误详情</summary><pre>{escape(result["detail"])}</pre></details>'
            if result["detail"]
            else ""
        )
        content = f'<div class="failure"><p class="error">无法采集（{dimensions}） · {escape(result["error"])}</p>{detail}</div>'
    return f"""<figure class="viewport" data-viewport="{name}">
      <figcaption><strong>{label}</strong><span>{dimensions}</span></figcaption>
      <time datetime="{timestamp}">{timestamp}</time>
      {content}
    </figure>"""
