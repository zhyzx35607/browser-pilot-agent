# 分页表格示例站

这个本地站点包含三页固定商品表格，表头相同，列为商品、分类、说明和编号。示例数据含中文、引号、逗号、单元格内换行和空单元格；第三页的“下一页”按钮处于禁用状态，可用来确认采集会在末页停止。`dynamic.html` 还提供一个通过本地 JSON 接口异步加载并在当前页面翻页的动态表格，接口数据共四页。

只对你有权访问的网页使用导出功能，并遵守网站条款与访问限制。需要登录时请先自行登录；`table-export` 不会绕过登录、验证码、付费墙或其他访问控制，也不会上传本地会话状态文件。浏览器配置目录和会话文件应像凭据一样妥善保管。

首次运行时，在仓库根目录同步依赖并安装 Chromium。`uv` 的安装方式见[仓库安装说明](../../README.md#安装与快速运行)。

```sh
uv sync --python 3.12
uv run playwright install chromium
```

在仓库根目录的第一个终端启动示例站并保持运行。

```sh
python3 examples/table_export/server.py
```

## 导出当前页的动态表格

在浏览器打开 `http://127.0.0.1:8765/dynamic.html`。页面通过本地接口 `GET /api/orders?page=1` 加载数据，随后显示概览表（`#orders-overview`）和动态商品表（`#dynamic-orders`）。在仓库根目录的另一个终端运行下面的命令，输入 `2` 并按 Enter 查看第二张表的预览，再按 Enter 确认导出。

```sh
uv run browser-pilot table-export http://127.0.0.1:8765/dynamic.html \
  --out results/table-export/dynamic-orders.csv
```

也可以用 `--table-index 2` 直接选表，查看预览后按 Enter 导出。

```sh
uv run browser-pilot table-export http://127.0.0.1:8765/dynamic.html \
  --table-index 2 --out results/table-export/dynamic-orders-by-index.csv
```

两条命令都按默认设置只采集第一页可见的两条商品记录。UTF-8 CSV 和同名 `.summary.md` 仅写入本地，CSV 包含“来源页”列。

可运行真实浏览器烟测。脚本会自动启动示例站，在 Chromium 中截取加载完成的第一页，并验证 CLI 导出的两份当前页 CSV。截图、CSV、摘要和日志保存在终端打印的临时产物目录中。

```sh
uv run python scripts/smoke_browser_table_csv.py
```

## 采集三页商品表格

第二个终端运行真实浏览器采集。命令会先打印列名和首批记录；按 Enter 确认后，会逐页点击“下一页”，最多采集 10 页：

```sh
uv run browser-pilot table-export http://127.0.0.1:8765/page-1.html \
  --table-selector "#orders" --next-selector "#next-page" \
  --max-pages 10 --out results/table-export/orders.csv
```

此处的 `#orders` 应匹配唯一的可见 HTML 表格；选择器没有匹配到表格或匹配多个表格时，命令会报错。也可以省略 `--table-selector`，改为在表格发现列表中交互选择。

完成后，CSV 应包含 7 条记录和原有四列，另附“来源页”列；同目录还会生成 `orders.summary.md`，列出实际采集的 3 页、7 行记录和停止原因。可以检查 CSV 中的引号、逗号、换行及空分类是否完整保留。将 `--max-pages` 改为 `1` 可验证只导出第一页的两条记录。

默认只导出当前页；省略 `--next-selector` 时不会翻页。设置大于 `1` 的 `--max-pages` 时必须同时提供 `--next-selector`；页数上限包含起始页。

也可以单独运行单页检查，确认页数上限包含起始页；因为配置了下一页选择器，摘要会说明达到上限后仍可能有后续页面：

```sh
uv run browser-pilot table-export http://127.0.0.1:8765/page-1.html \
  --table-selector "#orders" --next-selector "#next-page" \
  --max-pages 1 --out results/table-export/first-page.csv
```

完整的分页真实浏览器烟测入口为 `scripts/smoke_paginated_table_csv.py`；环境准备和运行步骤见仓库根目录 README 的“导出网页表格为 CSV”章节。原有的较轻量单页烟测仍可单独运行：

```sh
uv run python scripts/smoke_table_export.py
```

烟测会自动启动示例站，检查三页数据、单页上限、末页提示和重复页保护。按 `Ctrl+C` 停止手动启动的示例站。
