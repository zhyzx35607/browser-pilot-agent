# 失效链接检查示例站点

这个原创本地站点包含有效页面与锚点、跳转、404 页面、错误锚点和相对地址，可用于验证 `browser-pilot check-links` 会保留来源页面和中文链接文字。

在仓库根目录启动服务：

```sh
python3 examples/link_check/server.py
```

服务默认监听 `http://127.0.0.1:8765/`。将首页地址作为待检查页面；若要检查其他本地站点，可用 `--port` 选择空闲端口。

在另一个终端运行检查并生成 HTML、CSV 报告：

```sh
browser-pilot check-links http://127.0.0.1:8765/ --out results/link-check
```

打开生成的 HTML 报告，点击来源页面链接可以回到首页对应位置。

页面预设问题：

- “服务指南”指向有效页面和有效锚点。
- “旧版服务指南”经过 `/redirect-guide` 跳转到服务指南。
- “遗失的活动说明”返回 404。
- “联系支持”链接文字正确，但锚点拼成了 `#contcat`；正确锚点为 `#contact`。
- “隐私说明”使用相对地址，并指向有效的 `#privacy` 锚点。
