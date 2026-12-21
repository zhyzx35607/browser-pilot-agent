# 动态分页表格示例

这个本地站点通过 JSON 接口动态加载三页商品表；点击“下一页”会在当前页面替换表格行。数据包含中文、带逗号的单元格、带换行的说明，以及分别出现在第一页和第二页的完全重复记录。导出会保留重复行，不会自动去重。

## 启动示例站

在仓库根目录的一个终端运行：

```sh
python3 examples/paginated_table/server.py
```

打开 `http://127.0.0.1:8765/` 可手动查看。保持这个终端运行；完成导出后回到该终端按 `Ctrl+C` 停止服务。

## 导出三页

在仓库根目录的另一个终端运行以下命令。CLI 会先显示表格预览；按 Enter 确认后，它会点击“下一页”并采集最多三页：

```sh
uv run browser-pilot table-export http://127.0.0.1:8765/ \
  --table-selector "#orders" --next-selector "#next-page" \
  --max-pages 3 --out results/paginated-table/orders.csv --headless
```

命令会生成 UTF-8 CSV 和同名 `.summary.md`。CSV 预期有 6 行数据（含 1 条跨页重复记录）以及额外的“来源页”列；带逗号或换行的单元格会按 CSV 格式转义。第三页的“下一页”按钮禁用，采集会在末页停止。

首次使用时，如果项目依赖尚未安装，可先在仓库根目录运行 `uv sync --python 3.12` 和 `uv run playwright install chromium`。
