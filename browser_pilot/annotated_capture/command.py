"""Capture pages and provide a small browser-based PNG annotation editor."""

from __future__ import annotations

import base64
import html
import tempfile
from pathlib import Path
from typing import Any

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

from ..browser_session import open_browser_session, save_browser_session


def capture_page(
    url: str,
    output_path: str | Path,
    profile: str | Path | None = None,
    headed: bool = False,
    full_page: bool = True,
    timeout: int = 30_000,
) -> dict[str, Any]:
    """Capture a URL in Browser Pilot's persistent Chromium profile."""
    if not url.strip():
        raise ValueError("网址不能为空")
    if timeout < 1:
        raise ValueError("超时毫秒数须为正整数")

    output = Path(output_path).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        context = open_browser_session(playwright, headed=headed, profile=profile)
        try:
            metadata = _capture_in_context(
                context, url, output, full_page=full_page, timeout=timeout
            )
        finally:
            try:
                save_browser_session(context, profile=profile)
            finally:
                context.close()
    return metadata


def build_editor_html(
    original_png_bytes: bytes, output_name: str = "标注图.png"
) -> str:
    """Return a self-contained editor page with a PNG download button."""
    image_data = base64.b64encode(original_png_bytes).decode("ascii")
    safe_name = html.escape(Path(output_name).name, quote=True)
    return _EDITOR_HTML.replace("__IMAGE_DATA__", image_data).replace(
        "__OUTPUT_NAME__", safe_name
    )


def run_annotated_capture(
    url: str | None,
    output_path: str | Path,
    original_path: str | Path | None = None,
    profile: str | Path | None = None,
    full_page: bool = True,
    timeout: int = 30_000,
    headed: bool = True,
) -> dict[str, Any]:
    """Capture a page, retain its original PNG, and wait for an annotated download."""
    if url is not None and not url.strip():
        raise ValueError("网址不能为空")
    if timeout < 1:
        raise ValueError("超时毫秒数须为正整数")

    output = Path(output_path).expanduser().resolve()
    original = (
        Path(original_path).expanduser().resolve()
        if original_path is not None
        else output.with_name(f"{output.stem}-原图.png")
    )
    if output.suffix.lower() != ".png" or original.suffix.lower() != ".png":
        raise ValueError("原始截图和标注图片路径都须使用 .png 扩展名")
    if output == original:
        raise ValueError("标注图和原始截图须使用不同路径")
    if url is None and (original_path is None or not original.is_file()):
        raise FileNotFoundError("重新编辑时须提供已有的原始 PNG 截图路径")
    output.parent.mkdir(parents=True, exist_ok=True)
    original.parent.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as playwright:
        context = open_browser_session(playwright, headed=headed, profile=profile)
        try:
            if url is not None:
                source_page = context.new_page()
                metadata = _capture_in_context(
                    context, url, original, full_page=full_page, timeout=timeout,
                    page=source_page,
                )
            else:
                from PIL import Image

                with Image.open(original) as image:
                    if image.format != "PNG":
                        raise ValueError("重新编辑时原始截图须为 PNG 图片")
                    metadata = {
                        "screenshot": original,
                        "url": "",
                        "title": "",
                        "dimensions": list(image.size),
                        "capture_mode": "existing-original",
                    }
            editor = context.new_page()
            editor.set_content(
                build_editor_html(original.read_bytes(), output.name),
                wait_until="load",
                timeout=timeout,
            )
            editor.wait_for_function(
                "document.querySelector('#canvas').width > 0", timeout=timeout
            )

            if headed:
                print(
                    f"原始截图已保存：{original}\n"
                    f"请在浏览器编辑器中标注，然后点击“保存 PNG”。",
                    flush=True,
                )
                download = editor.wait_for_event("download", timeout=0)
            else:
                # Headless mode is for an end-to-end smoke run: add a visible sample
                # box and use the same editor download path as a person would.
                editor.get_by_test_id("tool-rect").click()
                bounds = editor.locator("#canvas").bounding_box()
                if bounds is None:
                    raise RuntimeError("无法定位标注画布")
                left, top = bounds["x"], bounds["y"]
                editor.mouse.move(left + bounds["width"] * 0.12, top + bounds["height"] * 0.14)
                editor.mouse.down()
                editor.mouse.move(left + bounds["width"] * 0.58, top + bounds["height"] * 0.42)
                editor.mouse.up()
                with editor.expect_download(timeout=timeout) as download_info:
                    editor.get_by_test_id("save-annotation").click()
                download = download_info.value

            download.save_as(str(output))
        except (PlaywrightTimeoutError, PlaywrightError, OSError) as exc:
            raise RuntimeError(f"网页截图或标注保存失败：{exc}") from exc
        finally:
            try:
                save_browser_session(context, profile=profile)
            finally:
                context.close()

    return {
        **metadata,
        "original": original,
        "annotated": output,
    }


def _capture_in_context(
    context: Any,
    url: str,
    output: Path,
    *,
    full_page: bool,
    timeout: int,
    page: Any | None = None,
) -> dict[str, Any]:
    page = page or context.new_page()
    with tempfile.NamedTemporaryFile(
        prefix=f".{output.stem}-", suffix=".png", dir=output.parent, delete=False
    ) as staged_file:
        staged_output = Path(staged_file.name)
    try:
        response = page.goto(url, wait_until="load", timeout=timeout)
        if response is not None and response.status >= 400:
            raise RuntimeError(f"网页返回 HTTP {response.status}：{url}")
        page.screenshot(
            path=str(staged_output),
            full_page=full_page,
            timeout=timeout,
            animations="disabled",
        )
        title = page.title().strip()
        from PIL import Image

        with Image.open(staged_output) as image:
            dimensions = list(image.size)
        staged_output.replace(output)
    finally:
        staged_output.unlink(missing_ok=True)
    return {
        "screenshot": output,
        "url": url,
        "title": title,
        "dimensions": dimensions,
        "capture_mode": "full-page" if full_page else "first-screen",
    }


_EDITOR_HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>网页截图标注</title>
<style>
* { box-sizing: border-box; }
body { margin: 0; color: #182230; font: 15px/1.45 system-ui, sans-serif; background: #eef2f6; }
.toolbar { position: sticky; z-index: 2; top: 0; display: flex; flex-wrap: wrap; gap: 8px; align-items: center; padding: 12px 16px; background: #fff; border-bottom: 1px solid #d8dee8; box-shadow: 0 2px 8px #18223012; }
button, input { min-height: 38px; border: 1px solid #c8d0dc; border-radius: 6px; background: #fff; color: inherit; font: inherit; }
button { padding: 6px 14px; cursor: pointer; }
button.active { color: #fff; border-color: #c92a2a; background: #c92a2a; }
button:disabled { opacity: .45; cursor: default; }
input { padding: 6px 10px; }
#text-value { width: min(260px, 45vw); }
#save { margin-left: auto; color: #fff; border-color: #176b43; background: #17834f; font-weight: 650; }
#status { color: #526071; }
main { padding: 18px; text-align: center; }
#canvas { display: block; max-width: min(100%, 1200px); max-height: calc(100vh - 105px); width: auto; height: auto; margin: 0 auto; background: #fff; box-shadow: 0 4px 24px #18223024; cursor: crosshair; touch-action: none; }
.hint { margin: 0 0 12px; color: #526071; }
</style>
</head>
<body data-output-name="__OUTPUT_NAME__">
<div class="toolbar" role="toolbar" aria-label="截图标注工具">
  <button type="button" data-testid="tool-rect" data-tool="rect" class="active">框选</button>
  <button type="button" data-testid="tool-arrow" data-tool="arrow">箭头</button>
  <button type="button" data-testid="tool-text" data-tool="text">文字</button>
  <input id="text-value" data-testid="text-input" aria-label="标注文字" placeholder="输入说明文字，再点击图片">
  <button type="button" id="undo" disabled>撤销</button>
  <button type="button" id="save" data-testid="save-annotation">保存 PNG</button>
  <span id="status" role="status">拖动画框或箭头；文字工具可在图片上放置说明。</span>
</div>
<main>
  <p class="hint">原图会单独保留；标注完成后点击“保存 PNG”。</p>
  <canvas id="canvas" aria-label="截图标注画布"></canvas>
</main>
<script>
(() => {
  const image = new Image();
  image.src = 'data:image/png;base64,__IMAGE_DATA__';
  const canvas = document.querySelector('#canvas');
  const ctx = canvas.getContext('2d');
  const actions = [];
  let tool = 'rect';
  let start = null;
  let preview = null;
  let scale = 1;
  const status = document.querySelector('#status');

  function drawAction(action) {
    const lineWidth = Math.max(3, scale * 3);
    ctx.save();
    ctx.strokeStyle = '#e52525';
    ctx.fillStyle = '#e52525';
    ctx.lineWidth = lineWidth;
    ctx.lineJoin = 'round';
    ctx.lineCap = 'round';
    if (action.type === 'box') {
      ctx.strokeRect(action.x, action.y, action.w, action.h);
    } else if (action.type === 'arrow') {
      const angle = Math.atan2(action.y2 - action.y1, action.x2 - action.x1);
      const head = Math.max(13, scale * 14);
      ctx.beginPath();
      ctx.moveTo(action.x1, action.y1);
      ctx.lineTo(action.x2, action.y2);
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(action.x2, action.y2);
      ctx.lineTo(action.x2 - head * Math.cos(angle - Math.PI / 6), action.y2 - head * Math.sin(angle - Math.PI / 6));
      ctx.lineTo(action.x2 - head * Math.cos(angle + Math.PI / 6), action.y2 - head * Math.sin(angle + Math.PI / 6));
      ctx.closePath();
      ctx.fill();
    } else if (action.type === 'text') {
      const size = Math.max(20, Math.round(scale * 23));
      ctx.font = `600 ${size}px system-ui, sans-serif`;
      const width = ctx.measureText(action.text).width;
      const pad = Math.max(5, scale * 6);
      ctx.fillStyle = '#fff3bf';
      ctx.fillRect(action.x, action.y - size - pad, width + pad * 2, size + pad * 2);
      ctx.strokeStyle = '#e52525';
      ctx.strokeRect(action.x, action.y - size - pad, width + pad * 2, size + pad * 2);
      ctx.fillStyle = '#b42318';
      ctx.fillText(action.text, action.x + pad, action.y - pad);
    }
    ctx.restore();
  }

  function redraw() {
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(image, 0, 0);
    actions.forEach(drawAction);
    if (preview) drawAction(preview);
    document.querySelector('#undo').disabled = actions.length === 0;
  }

  function point(event) {
    const bounds = canvas.getBoundingClientRect();
    return {
      x: (event.clientX - bounds.left) * canvas.width / bounds.width,
      y: (event.clientY - bounds.top) * canvas.height / bounds.height,
    };
  }

  document.querySelectorAll('[data-tool]').forEach((button) => {
    button.addEventListener('click', () => {
      tool = button.dataset.tool;
      document.querySelectorAll('[data-tool]').forEach((item) => item.classList.toggle('active', item === button));
      status.textContent = tool === 'text' ? '输入文字后点击图片放置说明。' : '在图片上拖动以添加标注。';
    });
  });
  document.querySelector('#undo').addEventListener('click', () => {
    actions.pop(); redraw(); status.textContent = '已撤销最近一项标注。';
  });
  canvas.addEventListener('pointerdown', (event) => {
    const p = point(event);
    if (tool === 'text') {
      const text = document.querySelector('#text-value').value.trim();
      if (!text) { status.textContent = '请先输入说明文字。'; document.querySelector('#text-value').focus(); return; }
      actions.push({ type: 'text', x: p.x, y: p.y, text });
      redraw();
      return;
    }
    start = p; canvas.setPointerCapture(event.pointerId);
  });
  canvas.addEventListener('pointermove', (event) => {
    if (!start) return;
    const p = point(event);
    preview = tool === 'rect'
      ? { type: 'box', x: start.x, y: start.y, w: p.x - start.x, h: p.y - start.y }
      : { type: 'arrow', x1: start.x, y1: start.y, x2: p.x, y2: p.y };
    redraw();
  });
  canvas.addEventListener('pointerup', (event) => {
    if (!start) return;
    const p = point(event);
    actions.push(tool === 'rect'
      ? { type: 'box', x: start.x, y: start.y, w: p.x - start.x, h: p.y - start.y }
      : { type: 'arrow', x1: start.x, y1: start.y, x2: p.x, y2: p.y });
    start = null; preview = null; redraw();
  });
  document.querySelector('#save').addEventListener('click', () => {
    canvas.toBlob((blob) => {
      if (!blob) { status.textContent = 'PNG 生成失败，请重试。'; return; }
      const link = document.createElement('a');
      link.href = URL.createObjectURL(blob);
      link.download = document.body.dataset.outputName;
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
      status.textContent = '标注图已保存。';
    }, 'image/png');
  });
  image.onload = () => {
    canvas.width = image.naturalWidth;
    canvas.height = image.naturalHeight;
    const fit = Math.min(1, 1200 / canvas.width, (window.innerHeight - 150) / canvas.height);
    scale = canvas.width / (canvas.width * fit);
    canvas.style.width = `${canvas.width * fit}px`;
    canvas.style.height = `${canvas.height * fit}px`;
    redraw();
  };
  image.onerror = () => { status.textContent = '无法载入原始截图。'; };
})();
</script>
</body>
</html>"""
