# 分页表格导出验收记录

执行命令：

```sh
python3 scripts/smoke_table_export.py
```

脚本启动本地三页示例站，并通过 `uv run ... browser-pilot table-export` 启动真实 Chromium 完整运行命令；未替换或模拟 Playwright 页面对象。CSV 使用 Python `csv` 模块重新读取核验，采集说明和终端提示也逐项检查。

| 场景 | 验收结果 |
| --- | --- |
| 三页完整采集 | 采集 3 页、7 行；列顺序为商品、分类、说明、编号、来源页，每页来源网址正确 |
| 单页上限 | `--max-pages 1` 只导出第一页的 2 行，并提示已达到最大页数 |
| 末页停止 | 第三页的下一页按钮不可用；提示已到末页，没有重复第三页 |
| 重复页面 | 表格内容重复时停止；重复页未再次写入 CSV |
| 延迟更新 | 等待异步表格更新后导出完整记录，不写入加载占位行 |
| 特殊字符 | 中文、逗号、双引号、单元格内换行和空单元格均按 CSV 规则保留 |
| 提交按钮保护 | 将表单提交按钮误选为下一页控件时命令拒绝点击，服务端未收到提交请求 |

结果：烟测通过。命令及浏览器运行环境使用 `$TMPDIR/venv`。

## 代码检查与回归

仓库 CI 工作流 `.github/workflows/ci.yml` 的浏览器冒烟和测试命令已按原顺序执行并全部通过：响应式预览、截图册、视觉对比、页面对比、`browser-pilot extract` 及其 CSV/截图产物检查、表单填写、页面监控、链接下载和下载采集。`uv run pytest -q` 当时通过 32 项；随后新增的表格分页及重复表头回归由专项浏览器测试覆盖。

```sh
UV_PROJECT_ENVIRONMENT="$TMPDIR/venv" uv run --offline --extra dev pytest -q --basetemp "$TMPDIR/pytest-temp" tests/test_table_export.py
```

结果：4 项通过（50.62 秒）。该文件使用真实 Chromium，覆盖 CLI 参数解析、单页表格读取、达到页数上限、下一页禁用时停止且不重复采集，以及冲突重复表头下三列名称唯一并保留全部单元格值。
