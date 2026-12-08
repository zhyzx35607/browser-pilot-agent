# 离线阅读包示例文章站

此目录包含用于验证 `browser-pilot read-pack` 的原创本地文章站。站点有两篇文章、站内导航、正文配图和延迟加载图片，便于检查正文识别及图片本地化。

在仓库根目录运行：

```bash
python3 -m http.server 8765 --directory examples/reading_pack
```

浏览器打开 `http://127.0.0.1:8765/`。可将以下地址传给采集命令：

- `http://127.0.0.1:8765/articles/quiet-garden.html`
- `http://127.0.0.1:8765/articles/field-notes.html`

正文位于 `article.post`，站点导航位于 `nav.site-nav`。每篇文章的正文后半部分各有一张 `loading="lazy"` 图片。
