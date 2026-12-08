# 分页表格第二轮验收记录

本轮用真实 Playwright 会话运行仓库三页中文示例，并从已安装的命令行入口完成交互式导出。补齐预览后的回车确认、CSV 逐行来源页和中文缺省列名，增强现有真实浏览器烟测。

## 命令行入口与运行环境

实际环境为 Python `3.11.18`、Playwright `1.65.3`、Chromium `159.0.8154.6`、Browser Pilot `0.1.0`。安装元数据中的命令行入口为 `browser-pilot = browser_pilot.cli:main`。

以下命令均实际退出 `0`。主帮助列出 `table-export` 和兼容别名 `tables`，子命令帮助列出表格选择器、下一页选择器、页数上限、输出路径和会话配置选项。

```sh
.venv/bin/browser-pilot --help
.venv/bin/browser-pilot table-export --help
.venv/bin/browser-pilot tables --help
```

## 交互式三页采集

在一个终端启动本地示例，实际分配端口为 `34015`。

```sh
.venv/bin/python -u examples/table_export/server.py --port 0
```

在另一个终端执行以下命令。浏览器会话配置目录放在系统临时目录，终端记录与导出结果放在被 Git 忽略的 `results/` 目录。

```sh
mkdir -p results/table-export-round2
table_export_profile=$(mktemp -d /tmp/browser-pilot-table-round2-profile.XXXXXX)
.venv/bin/browser-pilot table-export http://127.0.0.1:34015/page-1.html \
  --table-selector '#orders' --next-selector '#next-page' \
  --max-pages 10 --out results/table-export-round2/orders.csv \
  --profile "$table_export_profile" --headless |
  tee results/table-export-round2/terminal.txt
```

真实终端先显示以下预览，等待输入。按回车确认后开始采集。

```text
表格预览：商品清单（#orders）
表头：商品 | 分类 | 说明 | 编号
示例行 1：青瓷茶杯 | 厨房用品 | 釉面细腻，适合日常使用。 | CN-001
示例行 2：手工织巾 | 家纺 | 清洗前请先 "单独" 浸泡。 | CN-002
按 Enter 确认导出，输入 n 取消：
```

命令实际退出 `0`。Chromium 点击两次下一页按钮，终端逐页报告以下结果。

| 页码 | 实际来源网址 | 行数 |
| --- | --- | --- |
| 1 | `http://127.0.0.1:34015/page-1.html` | 2 |
| 2 | `http://127.0.0.1:34015/page-2.html` | 2 |
| 3 | `http://127.0.0.1:34015/page-3.html` | 3 |

最终报告采集完成，共 3 页、7 行，停止原因为“下一页按钮不可用，已到末页”。上限设置为 10 页，本次由末页禁用按钮触发停止。

## CSV 与采集说明

实际读取 `orders.csv` 并用 Python 标准库 `csv.DictReader` 复核。表头依次为“商品、分类、说明、编号、来源页”，编号从 `CN-001` 到 `CN-007` 各出现一次，来源页逐行对应上表的 2、2、3 行分布。中文内容、含逗号的“礼品, 节庆”、双引号、花瓶说明中的换行和手写卡片的空分类均正确保留。原始 CSV 中逗号字段加双引号，字段内双引号写为两个双引号，多行字段完整包在双引号内。

实际读取 `orders.summary.md`，其中记载采集 3 页、7 行，列出三页完整网址及各页行数，并记录上述末页停止原因。另对终端记录断言预览、确认提示、逐页进度依次出现，产物复核退出 `0`。

## 自动验证与脱敏检查

以下检查均已实际通过。

| 检查 | 实际结果 |
| --- | --- |
| `uv run --offline python scripts/smoke_table_export.py` | 退出 `0`，真实 Chromium 验证完整三页、单页上限、末页禁用按钮、重复页防护及特殊字符 |
| `uv run --offline pytest -q --basetemp /tmp/browser-pilot-table-export-round2-pytest` | 20 项通过，用时 199.10 秒 |
| `uv run --offline ruff check browser_pilot/table_export scripts/smoke_table_export.py tests/test_table_export.py` | 退出 `0` |
| `git diff --cached --check` | 退出 `0` |
| `gitleaks protect --staged --redact --no-banner` | 退出 `0`，未发现秘密 |

单页上限场景实际输出 1 页、2 行，停止原因为“已达到最大页数限制（1 页）”。重复页场景中表格先切换到第二页，再在网址变化时回到第一页，实际仅输出 2 页、4 行，停止原因为“下一页内容与已采集页面相同，已停止以避免重复采集”。烟测直接调用已安装的命令行程序，逐字段核对 CSV 与采集说明。

暂存清单经过人工复核和敏感模式扫描，浏览器配置目录、Cookie、会话状态文件及本地导出产物均未纳入提交。验收仅使用仓库内的本地示例数据。
