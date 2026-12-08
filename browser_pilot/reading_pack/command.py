"""Collect explicitly supplied pages into a browsable offline reading pack."""

from __future__ import annotations

import base64
import mimetypes
import re
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote_to_bytes, urlparse

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

from ..browser_session import open_browser_session, save_browser_session
from .report import write_article, write_index

_UNWANTED_ELEMENTS = (
    "script, style, noscript, iframe, form, button, input, select, textarea, "
    "nav, aside, [role='navigation'], [role='complementary'], [role='menu'], "
    "video, audio, source, track, object, embed, link, meta, base, "
    "[class*='back-link' i], [class*='breadcrumb' i], [class*='pagination' i], "
    "[class*='sidebar' i], [id*='sidebar' i], [class*='site-nav' i], "
    "[class*='share' i], [class*='social' i]"
)


def run_read_pack(
    urls: list[str],
    *,
    urls_file: str | Path | None,
    selector: str | None,
    out: str | Path,
    timeout: int,
    profile: str | Path | None = None,
    headed: bool = False,
) -> dict[str, object]:
    """Collect each listed URL once, then write HTML, Markdown, and local images."""
    if urls and urls_file:
        raise ValueError("请直接列出网址或使用 --urls-file，不能同时指定")
    if urls_file:
        urls = _read_urls(urls_file)
    else:
        urls = [url.strip() for url in urls if url.strip()]
    if not urls:
        raise ValueError("请至少提供一个网页地址或 --urls-file")

    output = Path(out).expanduser().resolve()
    article_dir = output / "articles"
    image_dir = output / "images"
    markdown_dir = output / "markdown"
    for directory in (article_dir, image_dir, markdown_dir):
        directory.mkdir(parents=True, exist_ok=True)

    entries: list[dict[str, object]] = []
    failures: list[dict[str, str]] = []
    with sync_playwright() as playwright:
        context = open_browser_session(playwright, headed=headed, profile=profile)
        try:
            for index, url in enumerate(urls, start=1):
                captured_at = datetime.now().astimezone().isoformat(timespec="seconds")
                page = context.new_page()
                try:
                    response = page.goto(url, wait_until="load", timeout=timeout)
                    if response is not None and response.status >= 400:
                        raise ValueError(f"网页返回 HTTP {response.status}")
                    _load_lazy_content(page)
                    extracted = _extract_content(page, selector)
                    title = extracted["title"] or page.title().strip() or "（页面未提供标题）"
                    slug = _slug(title, index)
                    image_failures = _save_images(
                        context,
                        url,
                        extracted["images"],
                        image_dir,
                        prefix=f"{index:03d}",
                    )
                    html_content = extracted["html"]
                    for image_index, image in enumerate(extracted["images"]):
                        local_path = image.get("local_path")
                        placeholder = f"read-pack-image://{image_index}"
                        if local_path:
                            html_content = html_content.replace(
                                placeholder, f"../images/{local_path}"
                            )
                        else:
                            html_content = html_content.replace(
                                f' src="{placeholder}"', ""
                            )
                    article_path = article_dir / f"{slug}.html"
                    markdown_path = markdown_dir / f"{slug}.md"
                    write_article(
                        article_path,
                        title=title,
                        url=url,
                        captured_at=captured_at,
                        content=html_content,
                    )
                    markdown = _to_markdown(html_content)
                    markdown_path.write_text(
                        _markdown_document(title, url, captured_at, markdown),
                        encoding="utf-8",
                    )
                    entry = {
                        "ok": True,
                        "url": url,
                        "title": title,
                        "captured_at": captured_at,
                        "article": f"articles/{slug}.html",
                        "markdown": f"markdown/{slug}.md",
                        "image_failures": image_failures,
                    }
                    entries.append(entry)
                    for image_failure in image_failures:
                        failures.append(
                            {
                                "url": url,
                                "error": f"图片采集失败：{image_failure}",
                            }
                        )
                except (PlaywrightError, PlaywrightTimeoutError, ValueError, OSError) as exc:
                    error = _failure_message(exc, timeout)
                    entries.append(
                        {
                            "ok": False,
                            "url": url,
                            "title": "",
                            "captured_at": captured_at,
                            "error": error,
                        }
                    )
                    failures.append({"url": url, "error": error})
                finally:
                    page.close()
        finally:
            try:
                save_browser_session(context, profile=profile)
            finally:
                context.close()

    index_path = write_index(entries, output / "index.html")
    return {
        "index": index_path,
        "successes": sum(1 for entry in entries if entry["ok"]),
        "failures": len(failures),
        "failed_items": failures,
        "entries": entries,
    }


def _read_urls(path: str | Path) -> list[str]:
    lines = Path(path).expanduser().read_text(encoding="utf-8").splitlines()
    return [line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")]


def _load_lazy_content(page) -> None:
    page.evaluate(
        """async () => {
          let previousHeight = 0;
          let stableRounds = 0;
          for (let step = 0; step < 160 && stableRounds < 2; step += 1) {
            const height = Math.max(document.body.scrollHeight, document.documentElement.scrollHeight);
            window.scrollTo(0, Math.min(height, window.scrollY + Math.max(500, window.innerHeight * 0.8)));
            await new Promise(resolve => setTimeout(resolve, 120));
            const nextHeight = Math.max(document.body.scrollHeight, document.documentElement.scrollHeight);
            stableRounds = nextHeight === previousHeight && window.scrollY + window.innerHeight >= nextHeight ? stableRounds + 1 : 0;
            previousHeight = nextHeight;
          }
          await new Promise(resolve => setTimeout(resolve, 250));
          window.scrollTo(0, 0);
        }"""
    )


def _extract_content(page, selector: str | None) -> dict[str, object]:
    result = page.evaluate(
        """({ selector, unwanted }) => {
          let selected;
          if (selector) {
            try {
              selected = document.querySelector(selector);
            } catch (error) {
              return { error: `正文选择器无效：${selector}` };
            }
            if (!selected) return { error: `找不到正文选择器：${selector}` };
          } else {
            const semanticArticles = Array.from(document.querySelectorAll('article'));
            const candidates = Array.from(document.querySelectorAll(
              'article, main, [role="main"], .article-content, .post-content, .entry-content, .content'
            ));
            const score = element => {
              const clone = element.cloneNode(true);
              clone.querySelectorAll(unwanted).forEach(node => node.remove());
              const text = (clone.innerText || clone.textContent || '').trim();
              if (text.length < 80) return -1;
              const links = Array.from(clone.querySelectorAll('a')).reduce((sum, link) => sum + (link.innerText || '').length, 0);
              const paragraphs = clone.querySelectorAll('p').length;
              const headings = clone.querySelectorAll('h1,h2,h3,h4').length;
              const images = clone.querySelectorAll('img').length;
              return text.length + paragraphs * 100 + headings * 80 + images * 45 - links * 2;
            };
            const articleCandidates = semanticArticles.filter(candidate => score(candidate) >= 0);
            const preferred = articleCandidates.length ? articleCandidates : candidates;
            preferred.sort((left, right) => score(right) - score(left));
            selected = preferred.find(candidate => score(candidate) >= 0);
            if (!selected) return { error: '未能自动识别正文，请使用 --selector 指定正文 CSS 选择器' };
          }
          const originalImages = Array.from(selected.querySelectorAll('img'));
          const clone = selected.cloneNode(true);
          Array.from(clone.querySelectorAll('img')).forEach((image, index) => {
            image.setAttribute('data-read-pack-source-index', String(index));
          });
          clone.querySelectorAll(unwanted).forEach(node => node.remove());
          const images = [];
          clone.querySelectorAll('img').forEach(image => {
            const sourceIndex = Number(image.getAttribute('data-read-pack-source-index'));
            const original = originalImages[sourceIndex];
            image.removeAttribute('data-read-pack-source-index');
            const source = original && (
              original.getAttribute('data-src') || original.getAttribute('data-lazy-src') ||
              original.getAttribute('data-original') || original.currentSrc || original.getAttribute('src')
            );
            image.removeAttribute('srcset');
            image.removeAttribute('sizes');
            for (const name of Array.from(image.attributes).map(attribute => attribute.name)) {
              if (name.toLowerCase().startsWith('on') || name === 'srcdoc') image.removeAttribute(name);
            }
            if (source) {
              const imageIndex = images.length;
              images.push({ url: new URL(source, document.baseURI).href });
              image.setAttribute('src', `read-pack-image://${imageIndex}`);
            } else {
              image.removeAttribute('src');
            }
          });
          clone.querySelectorAll('a').forEach(link => {
            const href = link.getAttribute('href') || '';
            if (/^\\s*javascript:/i.test(href)) link.removeAttribute('href');
            else if (href) link.setAttribute('href', new URL(href, document.baseURI).href);
            for (const name of Array.from(link.attributes).map(attribute => attribute.name)) {
              if (name.toLowerCase().startsWith('on')) link.removeAttribute(name);
            }
          });
          [clone, ...clone.querySelectorAll('*')].forEach(node => {
            for (const name of Array.from(node.attributes).map(attribute => attribute.name)) {
              if (name.toLowerCase().startsWith('on') || name === 'srcdoc') node.removeAttribute(name);
            }
            node.removeAttribute('style');
          });
          const heading = selected.matches('h1,h2') ? selected : selected.querySelector('h1,h2');
          const title = heading ? (heading.innerText || heading.textContent || '').replace(/\\s+/g, ' ').trim() : '';
          return { html: clone.innerHTML, images, title };
        }""",
        {"selector": selector, "unwanted": _UNWANTED_ELEMENTS},
    )
    if result.get("error"):
        raise ValueError(str(result["error"]))
    return result


def _save_images(
    context,
    page_url: str,
    images: list[dict[str, str]],
    directory: Path,
    *,
    prefix: str,
) -> list[str]:
    failed: list[str] = []
    saved_by_url: dict[str, str] = {}
    for image in images:
        image_url = image["url"]
        if image_url in saved_by_url:
            image["local_path"] = saved_by_url[image_url]
            continue
        try:
            data, content_type = _read_image(context, image_url, referer=page_url)
            extension = _image_extension(image_url, content_type)
            relative_path = f"{prefix}-{len(saved_by_url) + 1:03d}{extension}"
            (directory / relative_path).write_bytes(data)
            image["local_path"] = relative_path
            saved_by_url[image_url] = relative_path
        except (PlaywrightError, OSError, ValueError) as exc:
            image["local_path"] = ""
            failed.append(f"{image_url}（{exc}）")
    return failed


def _read_image(
    context,
    image_url: str,
    *,
    referer: str,
) -> tuple[bytes, str]:
    if image_url.startswith("data:"):
        header, encoded = image_url.split(",", maxsplit=1)
        content_type = header[5:].split(";", maxsplit=1)[0] or "application/octet-stream"
        if ";base64" in header:
            return base64.b64decode(encoded), content_type
        return unquote_to_bytes(encoded), content_type
    if image_url.startswith(("http://", "https://")):
        response = context.request.get(
            image_url, timeout=30_000, headers={"Referer": referer}
        )
        if not response.ok:
            raise ValueError(f"HTTP {response.status}")
        return response.body(), response.headers.get("content-type", "")
    raise ValueError("图片地址类型不受支持")


def _image_extension(image_url: str, content_type: str) -> str:
    media_type = content_type.split(";", maxsplit=1)[0].strip().lower()
    extension = mimetypes.guess_extension(media_type) if media_type else None
    if extension == ".jpe":
        extension = ".jpg"
    if extension:
        return extension
    suffix = Path(urlparse(image_url).path).suffix.lower()
    return suffix if re.fullmatch(r"\.[a-z0-9]{1,8}", suffix) else ".img"


def _slug(title: str, index: int) -> str:
    value = re.sub(r"[^\w-]+", "-", title.casefold(), flags=re.UNICODE).strip("-_")[:48]
    return f"{index:03d}-{value or 'article'}"


def _failure_message(exc: Exception, timeout: int) -> str:
    if isinstance(exc, PlaywrightTimeoutError):
        return f"页面加载超过 {timeout / 1000:g} 秒时限"
    if isinstance(exc, ValueError):
        return str(exc)
    if isinstance(exc, OSError):
        return f"无法保存阅读内容：{exc}"
    return "浏览器无法打开或读取此页面"


def _markdown_document(title: str, url: str, captured_at: str, content: str) -> str:
    return f"# {title}\n\n原网址：{url}\n\n采集时间：{captured_at}\n\n---\n\n{content.strip()}\n"


class _MarkdownParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.links: list[str] = []
        self.lists: list[dict[str, int | str]] = []
        self.pre_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag in {"p", "div", "figure", "section", "ul", "ol", "blockquote"}:
            self.parts.append("\n\n")
        if tag in {"ul", "ol"}:
            self.lists.append({"type": tag, "count": 0})
        elif tag == "pre":
            self.pre_depth += 1
            self.parts.append("\n\n```\n")
        elif tag == "code" and not self.pre_depth:
            self.parts.append("`")
        elif tag.startswith("h") and len(tag) == 2 and tag[1].isdigit():
            self.parts.append("\n\n" + "#" * int(tag[1]) + " ")
        elif tag == "br":
            self.parts.append("\n")
        elif tag == "li":
            if self.lists:
                current = self.lists[-1]
                current["count"] = int(current["count"]) + 1
                marker = f"{current['count']}." if current["type"] == "ol" else "-"
                indent = "  " * (len(self.lists) - 1)
                self.parts.append(f"\n{indent}{marker} ")
            else:
                self.parts.append("\n- ")
        elif tag in {"strong", "b"}:
            self.parts.append("**")
        elif tag in {"em", "i"}:
            self.parts.append("*")
        elif tag == "a":
            self.links.append(attributes.get("href") or "")
            self.parts.append("[")
        elif tag == "img":
            alt = (attributes.get("alt") or "").replace("]", "\\]")
            src = attributes.get("src") or ""
            if src:
                self.parts.append(f"![{alt}]({src})")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"p", "div", "figure", "section", "ul", "ol", "blockquote"}:
            if tag in {"ul", "ol"} and self.lists:
                self.lists.pop()
            self.parts.append("\n\n")
        elif tag == "pre":
            self.parts.append("\n```\n\n")
            self.pre_depth = max(0, self.pre_depth - 1)
        elif tag == "code" and not self.pre_depth:
            self.parts.append("`")
        elif tag in {"strong", "b"}:
            self.parts.append("**")
        elif tag in {"em", "i"}:
            self.parts.append("*")
        elif tag == "a" and self.links:
            href = self.links.pop()
            if href:
                self.parts.append(f"]({href})")
            else:
                self.parts.append("]")

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def _to_markdown(content: str) -> str:
    parser = _MarkdownParser()
    parser.feed(content)
    markdown = "".join(parser.parts)
    markdown = re.sub(r"(?m)^[ \t]+", "", markdown)
    markdown = re.sub(r"[ \t]+\n", "\n", markdown)
    markdown = re.sub(r"\n{3,}", "\n\n", markdown)
    return markdown.strip()
