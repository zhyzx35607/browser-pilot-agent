# 网页视觉比较演示

这是一个无需外部资源的原创静态演示站，用来演示视觉基线和改版报告。`index.html` 是基线版，`v2.html` 是改版版；两页保持主要布局一致，并稳定展示三处变化：主按钮右移 36 像素、按钮由蓝色改为红棕色、服务卡片多一项使页面变高。

## 启动与比较

在仓库根目录运行以下命令。第一个终端启动本地静态服务器：

```sh
python3 -m http.server 8765 --directory examples/visual_compare
```

在第二个终端先保存基线版，再让比较命令采集改版版：

```sh
uv run browser-pilot visual-baseline http://127.0.0.1:8765/ \
  --out results/visual-baseline
uv run browser-pilot visual-compare results/visual-baseline \
  --url http://127.0.0.1:8765/v2.html --out results/visual-compare --launch
```

浏览器会打开 `results/visual-compare/report.html`。报告可离线查看，提供两种尺寸的前后截图、滑动对比、差异高亮、变化像素比例和实际图片尺寸。基线目录保存 `baseline.json` 与 `images/desktop.png`、`images/mobile.png`；比较目录也包含前后截图和差异 PNG，可直接查看原图。基线命令不会覆盖已有目录中的基线；只有明确添加 `--update` 才会更新。

自动启动服务、运行真实浏览器命令并验证已知变化：

```sh
uv run python scripts/smoke_visual_compare.py
```

两页中的 `data-smoke-change` 属性标记预期变化区域，供端到端冒烟核对：`button-position`、`button-color` 和 `content-height`。

## 直接比较两个网址

保持上面的本地静态服务器运行，在另一个终端使用 `screenshot-compare urls` 直接采集两页并生成差异报告：

```sh
uv run browser-pilot screenshot-compare urls \
  http://127.0.0.1:8765/ http://127.0.0.1:8765/v2.html \
  --out results/visual-urls-compare --viewport 960x640 --launch
```

报告目录包含前后截图、并排图、差异图和离线 HTML 报告。截图按像素比较，动画、时间戳、随机推荐内容或远程内容的变化可能被标红；固定测试数据、停用动画或等内容稳定后再采集，可以减少无关差异。
