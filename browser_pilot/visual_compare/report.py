"""生成可离线打开的网页视觉差异报告。"""

from __future__ import annotations

from html import escape
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit


def _split_http_url(url: str):
    try:
        parts = urlsplit(url)
        hostname = parts.hostname
        port = parts.port
    except ValueError:
        return None
    if (
        parts.scheme.lower() not in {"http", "https"}
        or not hostname
        or any(character.isspace() or ord(character) < 32 for character in parts.netloc)
        or "\\" in parts.netloc
    ):
        return None
    return parts, hostname, port


def sanitize_url(url: str) -> str:
    parsed = _split_http_url(url)
    if parsed is None:
        return "（网址已隐藏）"
    parts, hostname, port = parsed
    host = f"[{hostname}]" if ":" in hostname else hostname
    netloc = f"{host}:{port}" if port is not None else host
    return urlunsplit((parts.scheme, netloc, parts.path, "", ""))


def url_requires_explicit_override(url: str) -> bool:
    parsed = _split_http_url(url)
    if parsed is None:
        return True
    parts, _, _ = parsed
    return (
        "@" in parts.netloc
        or "?" in url.split("#", 1)[0]
        or "#" in url
    )


def write_visual_report(
    comparisons: list[dict[str, Any]], path: str | Path, *, url: str = ""
) -> Path:
    """Write a Chinese report with a movable before/after reveal and local images."""
    report_path = Path(path).expanduser().resolve()
    report_path.parent.mkdir(parents=True, exist_ok=True)
    sections: list[str] = []
    for index, comparison in enumerate(comparisons):
        refs: dict[str, str] = {}
        for key in ("before", "after", "diff"):
            image_path = Path(comparison[key]).expanduser().resolve()
            if not image_path.is_relative_to(report_path.parent):
                raise ValueError("报告图片须保存在报告目录中，确保报告可离线打开")
            refs[key] = escape(image_path.relative_to(report_path.parent).as_posix(), quote=True)

        label = escape(str(comparison.get("label", comparison.get("name", "页面"))))
        width, height = comparison["dimensions"]
        before_width, before_height = comparison["before_dimensions"]
        after_width, after_height = comparison["after_dimensions"]
        changed = int(comparison["changed_pixels"])
        total = int(comparison["total_pixels"])
        percent = changed * 100 / total if total else 0.0
        if (before_width, before_height) == (after_width, after_height):
            size_note = f"图片尺寸未变化：{before_width} × {before_height} 像素。"
        else:
            size_note = (
                f"图片尺寸变化：前图 {before_width} × {before_height} 像素，"
                f"后图 {after_width} × {after_height} 像素。"
                "差异图以左上角对齐；原图按比例显示，没有拉伸。"
            )
        viewport = comparison.get("viewport", [])
        viewport_note = (
            f"采集视口 {viewport[0]} × {viewport[1]} 像素。" if len(viewport) == 2 else ""
        )
        section = f"""<section class="comparison" aria-labelledby="title-{index}">
  <h2 id="title-{index}">{label}</h2>
  <p class="summary">变化像素：<strong>{changed:,}</strong> / {total:,}（{percent:.2f}%）。{escape(size_note)} {escape(viewport_note)}</p>
  <div class="image-grid">
    <figure><figcaption>修改前 <a href="{refs['before']}" target="_blank" rel="noopener">查看原图</a><span>{before_width} × {before_height}</span></figcaption><a class="image-link" href="{refs['before']}" target="_blank" rel="noopener"><img src="{refs['before']}" alt="{label}修改前截图"></a></figure>
    <figure><figcaption>修改后 <a href="{refs['after']}" target="_blank" rel="noopener">查看原图</a><span>{after_width} × {after_height}</span></figcaption><a class="image-link" href="{refs['after']}" target="_blank" rel="noopener"><img src="{refs['after']}" alt="{label}修改后截图"></a></figure>
  </div>
  <div class="slider-row"><label for="slider-{index}">前后滑动对比</label><input class="visual-slider" id="slider-{index}" type="range" min="0" max="100" value="50" aria-label="{label}前后滑动对比"><output id="value-{index}">50%</output></div>
  <figure class="overlay-figure"><figcaption>拖动滑块查看前后变化</figcaption><div class="overlay-stage"><img class="overlay-before" src="{refs['before']}" alt="{label}修改前"><div class="overlay-after-layer"><img class="overlay-after" src="{refs['after']}" alt="{label}修改后"></div><span class="overlay-divider" aria-hidden="true"></span></div></figure>
  <figure class="diff-figure"><figcaption>差异高亮（红色为变化像素） <a href="{refs['diff']}" target="_blank" rel="noopener">查看原图</a><span>{width} × {height}</span></figcaption><a class="image-link" href="{refs['diff']}" target="_blank" rel="noopener"><img src="{refs['diff']}" alt="{label}差异高亮图"></a></figure>
</section>
<script>
(() => {{
  const section = document.querySelectorAll('.comparison')[{index}];
  const slider = section.querySelector('.visual-slider');
  const afterLayer = section.querySelector('.overlay-after-layer');
  const after = section.querySelector('.overlay-after');
  const divider = section.querySelector('.overlay-divider');
  const stage = section.querySelector('.overlay-stage');
  const value = section.querySelector('output');
  const before = section.querySelector('.overlay-before');
  function sizeStage() {{
    if (!before.naturalWidth || !after.naturalWidth) return;
    const maxWidth = Math.max(before.naturalWidth, after.naturalWidth);
    const maxHeight = Math.max(before.naturalHeight, after.naturalHeight);
    const scale = Math.min(1, stage.parentElement.clientWidth / maxWidth);
    stage.style.width = (maxWidth * scale) + 'px';
    stage.style.height = (maxHeight * scale) + 'px';
    before.style.width = (before.naturalWidth * scale) + 'px';
    after.style.width = (after.naturalWidth * scale) + 'px';
    moveSlider();
  }}
  function moveSlider() {{
    const amount = Number(slider.value);
    const revealWidth = stage.clientWidth * amount / 100;
    const clippedWidth = Math.max(0, after.clientWidth - revealWidth);
    after.style.clipPath = 'inset(0 ' + clippedWidth + 'px 0 0)';
    afterLayer.style.clipPath = 'inset(0 ' + (100 - amount) + '% 0 0)';
    divider.style.left = amount + '%';
    value.value = amount + '%';
    value.textContent = amount + '%';
  }}
  slider.addEventListener('input', moveSlider);
  before.addEventListener('load', sizeStage);
  after.addEventListener('load', sizeStage);
  window.addEventListener('resize', sizeStage);
  sizeStage(); moveSlider();
}})();
</script>"""
        sections.append(section)

    safe_url = escape(sanitize_url(url), quote=True) if url else "未提供"
    document = f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>网页视觉变化报告</title>
  <style>
    :root {{ color-scheme: light; font-family: system-ui, -apple-system, "Segoe UI", sans-serif; color: #20252b; background: #f3f5f7; }}
    * {{ box-sizing: border-box; }}
    body {{ max-width: 1240px; margin: 0 auto; padding: 28px; }}
    h1 {{ margin-bottom: 8px; font-size: 28px; }}
    .intro {{ margin-top: 0; color: #56616b; line-height: 1.7; overflow-wrap: anywhere; }}
    .comparison {{ margin: 24px 0; padding: 22px; border: 1px solid #dce1e6; border-radius: 12px; background: #fff; box-shadow: 0 3px 14px #18222b0a; }}
    h2 {{ margin: 0 0 8px; font-size: 21px; }}
    .summary {{ line-height: 1.7; color: #3c4650; }}
    .image-grid {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; align-items: start; }}
    figure {{ min-width: 0; margin: 12px 0 20px; }}
    figcaption {{ display: flex; flex-wrap: wrap; align-items: baseline; gap: 10px; margin-bottom: 8px; font-weight: 650; }}
    figcaption span {{ margin-left: auto; color: #66717c; font-size: 13px; font-weight: 400; }}
    figcaption a {{ color: #075db3; font-size: 13px; font-weight: 500; }}
    .image-link {{ display: inline-block; max-width: 100%; line-height: 0; }}
    .image-link img {{ display: block; max-width: 100%; height: auto; border: 1px solid #dce1e6; }}
    .slider-row {{ display: flex; align-items: center; gap: 12px; max-width: 600px; margin: 8px 0; }}
    .slider-row label {{ font-weight: 650; white-space: nowrap; }}
    .slider-row input {{ flex: 1; min-width: 80px; }}
    .slider-row output {{ min-width: 42px; text-align: right; font-variant-numeric: tabular-nums; }}
    .overlay-stage {{ position: relative; max-width: 100%; overflow: hidden; background: #e9edf0; }}
    .overlay-after-layer {{ position: absolute; top: 0; left: 0; width: 100%; height: 100%; overflow: hidden; background: #e9edf0; }}
    .overlay-stage img {{ position: absolute; top: 0; left: 0; display: block; max-width: none; height: auto; }}
    .overlay-divider {{ position: absolute; top: 0; bottom: 0; left: 50%; z-index: 2; width: 2px; background: #fff; box-shadow: 0 0 3px #0008; pointer-events: none; }}
    .diff-figure {{ margin-top: 26px; }}
    @media (max-width: 720px) {{ body {{ padding: 14px; }} .comparison {{ padding: 14px; }} .image-grid {{ grid-template-columns: 1fr; }} }}
  </style>
</head>
<body>
  <h1>网页视觉变化报告</h1>
  <p class="intro">页面：{safe_url}<br>前后截图和差异图保存在本目录，可断网查看。红色像素表示截图中的可见变化，比例不代表变化的语义或严重程度。<br>页面地址已去除凭据、查询参数和片段；截图仍可能包含页面中的私人信息，请妥善保管，分享前先检查图片。</p>
  {''.join(sections)}
</body>
</html>
"""
    report_path.write_text(document, encoding="utf-8")
    return report_path
