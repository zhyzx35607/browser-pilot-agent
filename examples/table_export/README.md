# 分页表格示例站

这个本地站点包含三页商品表格，表头相同，列为商品、分类、说明和编号。示例数据含中文、引号、逗号、单元格内换行和空单元格；第三页的“下一页”按钮处于禁用状态，可用来确认采集会在末页停止。

在仓库根目录的第一个终端启动示例站：

```sh
python3 examples/table_export/server.py
```

第二个终端运行真实浏览器采集。命令会先打印列名和首批记录；按 Enter 确认后，会逐页点击“下一页”，最多采集 10 页：

```sh
uv run browser-pilot table-export http://127.0.0.1:8765/page-1.html \
  --table-selector "#orders" --next-selector "#next-page" \
  --max-pages 10 --out results/table-export/orders.csv
```

完成后，CSV 应包含 7 条记录和原有四列，另附“来源页”列；同目录还会生成 `orders.summary.md`，列出实际采集的 3 页、7 行记录和停止原因。可以检查 CSV 中的引号、逗号、换行及空分类是否完整保留。将 `--max-pages` 改为 `1` 可验证只导出第一页的两条记录。

也可以单独运行单页检查，确认页数上限包含起始页，摘要会说明已达到一页上限：

```sh
uv run browser-pilot table-export http://127.0.0.1:8765/page-1.html \
  --table-selector "#orders" --next-selector "#next-page" \
  --max-pages 1 --out results/table-export/first-page.csv
```

也可以一次运行完整的真实浏览器烟测：

```sh
uv run python scripts/smoke_table_export.py
```

烟测会自动启动示例站，检查三页数据、单页上限、末页提示和重复页保护。按 `Ctrl+C` 停止手动启动的示例站。
