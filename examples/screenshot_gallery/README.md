# 响应式截图示例站

`index.html`、`studio.html` 和 `journal.html` 是三个全中文的响应式本地页面。手机下主内容从左右分栏变为上下排列，桌面与手机可通过全页截图直接比较。

在仓库根目录启动示例站，并另开终端运行截图画廊烟测：

```sh
python3 -m http.server 8765 --directory examples/screenshot_gallery

uv run browser-pilot screenshots examples/screenshot_gallery/urls.txt \
  --out results/gallery --desktop 1440x900 --mobile 390x844

uv run python scripts/smoke_screenshot_gallery.py --launch
```
