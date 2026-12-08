"""Write standalone HTML pages for an offline reading pack."""

from __future__ import annotations

from html import escape
from pathlib import Path
from typing import Any


def write_article(
    path: str | Path,
    *,
    title: str,
    url: str,
    captured_at: str,
    content: str,
) -> Path:
    article_path = Path(path).resolve()
    article_path.parent.mkdir(parents=True, exist_ok=True)
    document = f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{escape(title)}</title>
  <style>
    :root {{ color: #24322d; background: #f4f3ed; font: 17px/1.8 system-ui, sans-serif; }}
    body {{ max-width: 760px; margin: 0 auto; padding: 36px 24px 64px; }}
    h1 {{ margin: 0 0 18px; font-size: clamp(2rem, 5vw, 3rem); line-height: 1.2; }}
    .source {{ padding-bottom: 24px; border-bottom: 1px solid #d4d6ca; color: #647067; font-size: 14px; }}
    .source a {{ display: block; margin-top: 5px; overflow-wrap: anywhere; color: #286b58; }}
    main {{ padding-top: 26px; }}
    main img {{ display: block; max-width: 100%; height: auto; margin: 22px auto; border-radius: 8px; }}
    main figure {{ margin: 24px 0; }} main figcaption {{ color: #647067; font-size: 14px; }}
    main blockquote {{ margin: 22px 0; padding-left: 18px; border-left: 3px solid #87a894; color: #516259; }}
    main pre {{ overflow-x: auto; padding: 14px; background: #e9e9e1; border-radius: 6px; }}
    main table {{ border-collapse: collapse; }} main th, main td {{ padding: 6px 10px; border: 1px solid #c8cec4; }}
  </style>
</head>
<body>
  <h1>{escape(title)}</h1>
  <p class="source">原网址：<a href="{escape(url, quote=True)}">{escape(url)}</a><br>采集时间：<time>{escape(captured_at)}</time></p>
  <main>{content}</main>
</body>
</html>
"""
    article_path.write_text(document, encoding="utf-8")
    return article_path


def write_index(entries: list[dict[str, Any]], path: str | Path) -> Path:
    index_path = Path(path).resolve()
    index_path.parent.mkdir(parents=True, exist_ok=True)
    successes = sum(1 for entry in entries if entry["ok"])
    failed_articles = len(entries) - successes
    cards = "\n".join(_entry_card(entry) for entry in entries)
    document = f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>离线阅读包</title>
  <style>
    :root {{ color: #24322d; background: #f4f3ed; font: 16px/1.6 system-ui, sans-serif; }}
    body {{ max-width: 980px; margin: 0 auto; padding: 34px 22px 60px; }}
    h1 {{ margin: 0 0 8px; font-size: 30px; }} .summary {{ margin: 0 0 22px; color: #657169; }}
    .entry {{ margin: 14px 0; padding: 20px 22px; border: 1px solid #d8dbd1; border-radius: 11px; background: #fff; }}
    h2 {{ margin: 0 0 5px; font-size: 21px; }} .source {{ overflow-wrap: anywhere; color: #286b58; }}
    time {{ display: block; margin: 8px 0; color: #657169; font-size: 14px; }}
    .actions {{ display: flex; gap: 18px; }} .error {{ color: #a52c2c; }}
    .image-error {{ margin: 8px 0; color: #8a5320; overflow-wrap: anywhere; }}
    @media (max-width: 600px) {{ body {{ padding: 22px 14px; }} .entry {{ padding: 16px; }} }}
  </style>
</head>
<body>
  <h1>离线阅读包</h1>
  <p class="summary">共 {len(entries)} 项，成功保存 {successes} 篇，文章失败 {failed_articles} 项。</p>
  <main>{cards or '<p>没有可显示的网页。</p>'}</main>
</body>
</html>
"""
    index_path.write_text(document, encoding="utf-8")
    return index_path


def _entry_card(entry: dict[str, Any]) -> str:
    title = escape(entry.get("title") or entry["url"])
    url = escape(entry["url"], quote=True)
    if not entry["ok"]:
        return f"""<article class="entry">
  <h2>{title}</h2><a class="source" href="{url}">{escape(entry['url'])}</a>
  <p class="error">采集失败：{escape(entry['error'])}</p>
</article>"""
    image_failures = "".join(
        f'<p class="image-error">图片未保存：{escape(failure)}</p>'
        for failure in entry.get("image_failures", [])
    )
    return f"""<article class="entry">
  <h2><a href="{escape(entry['article'], quote=True)}">{title}</a></h2>
  <a class="source" href="{url}">{escape(entry['url'])}</a>
  <time>{escape(entry['captured_at'])}</time>
  <p class="actions"><a href="{escape(entry['article'], quote=True)}">离线阅读</a>
  <a href="{escape(entry['markdown'], quote=True)}">打开 Markdown</a></p>
  {image_failures}
</article>"""
