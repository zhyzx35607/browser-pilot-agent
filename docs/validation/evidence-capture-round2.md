# 批量网页截图证据包 Round 2 验证

验证日期：2026-12-12。此次验证覆盖多网址全页截图、HTML/PDF 导出、结果页缩略图及原网页链接，并使用仓库自带的本地示例网页。

## 本地端到端验证

`8765` 已被占用，首次请求该端口时得到 HTTP 404；改用 `18765` 后，两页均返回 HTTP 200。启动示例站的命令：

```sh
python3 -m http.server 18765 --bind 127.0.0.1 --directory examples/screenshot_gallery
```

批量采集命令：

```sh
uv run browser-pilot evidence-capture \
  http://127.0.0.1:18765/index.html \
  http://127.0.0.1:18765/studio.html \
  --out /tmp/evidence-capture-round2-success
```

命令退出码为 `0`，输出“成功 2 个，失败 0 个”，并生成 `evidence.html`、`evidence.pdf` 和两张 PNG：`0001.png` 为 1280×1517，`0002.png` 为 1280×1528。PDF 为 A4 两页、490285 字节；`pdftotext` 可提取两页标题、来源网址和采集时间。

使用真实 Chromium 打开生成的 HTML 结果页并检查卡片、链接、缩略图及原网页跳转：

```sh
uv run python - <<'PY'
from pathlib import Path
from playwright.sync_api import sync_playwright

report = Path('/tmp/evidence-capture-round2-success/evidence.html')
urls = [
    'http://127.0.0.1:18765/index.html',
    'http://127.0.0.1:18765/studio.html',
]
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page()
    page.goto(report.as_uri(), wait_until='load')
    assert page.locator('article.evidence').count() == 2
    assert page.locator('a.source').evaluate_all(
        'links => links.map(link => link.href)'
    ) == urls
    assert page.locator('img.thumbnail').evaluate_all(
        'images => images.every(image => image.complete && image.naturalWidth > 0)'
    )
    with page.expect_popup() as popup_info:
        page.locator('a.source').first.click()
    original = popup_info.value
    original.wait_for_load_state('load')
    assert original.url == urls[0]
    print(page.locator('.summary').inner_text())
    print('原网页链接已打开：', original.url, original.title())
    browser.close()
PY
```

检查通过：结果页显示“共 2 个页面，成功保存 2 张截图”；两张缩略图均加载，来源链接与输入网址一致；点击首条来源链接打开本地示例页“野间家居 · 日常器物”。

## 自动化测试

```sh
uv run --extra dev pytest -q tests/test_evidence_capture_cli.py
```

结果：`1 passed in 180.37s`。测试使用真实 Chromium 和仓库内长页面，检查批量 PDF、全页截图高度、指定元素截图尺寸、结果页来源链接和缩略图。
