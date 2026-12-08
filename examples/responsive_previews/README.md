# 山序响应式演示站

本地原创的中文户外品牌样站，含“本季精选”和“关于山序”两个页面，用 CSS 绘制场景与商品示意图。页面支持手机、平板和桌面布局，无须加载外部字体、图片或脚本。

在仓库根目录启动服务：

```sh
python3 -m http.server 8765 --directory examples/responsive_previews
```

新开终端，用 Browser Pilot 采集两个页面：

```sh
printf 'http://127.0.0.1:8765/\nhttp://127.0.0.1:8765/studio.html\n' > /tmp/预览网址.txt
uv run browser-pilot responsive-previews /tmp/预览网址.txt --out results/山序预览
```

生成的离线预览册位于 `results/山序预览/index.html`，可直接在浏览器打开。页面的桌面、平板、手机截图按全页模式并排展示。
