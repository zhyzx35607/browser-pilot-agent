# 分页表格第三轮验收记录

本轮在当前工作区重新验证 `table-export` 命令行入口和真实 Chromium 分页采集，并记录可在仓库根目录复现的命令。验证日期为 2026-12-08。

## 命令行入口

环境版本为 Python `3.11.18`、browser-pilot `0.1.0`、Playwright `1.65.3`、Chromium `159.0.8154.6`。通过已安装的 `browser-pilot` 命令检查子命令帮助，命令退出码为 `0`，参数占位符以简体中文显示，列出表格选择器、下一页选择器、页数上限、CSV 输出路径和浏览器配置目录。

```sh
uv run --offline browser-pilot table-export --help
```

## 真实浏览器烟测

以下烟测实际启动 Chromium，通过安装后的 `browser-pilot table-export` 入口访问仓库内的三页中文示例站。命令退出码为 `0`，终端输出如下。

```sh
uv run --offline python scripts/smoke_table_export.py
```

```text
表格导出烟测通过：已用真实 Chromium 验证三页、单页、末页禁用按钮、重复页防护、异步加载、提交按钮拦截及 CSV 特殊字符。
```

烟测检查了三页共 7 条记录、单页上限、末页禁用按钮、重复页停止、异步加载稳定后采集、提交按钮拦截，以及中文、空单元格、逗号、双引号和单元格换行。它逐字段读取 CSV，并核对采集说明中的页数、行数及停止原因。烟测临时生成的 CSV、说明文件和浏览器配置均放在系统临时目录中。

## 自动测试与代码检查

分页导出及表格提取测试均通过，共 `4` 项，用时 `68.98` 秒。

```sh
uv run --offline --extra dev pytest -q \
  --basetemp /tmp/browser-pilot-table-export-round3-pytest-rerun \
  tests/test_table_export.py tests/test_table_extraction.py
```

Ruff 检查通过。

```sh
uv run --offline --extra dev ruff check \
  browser_pilot/table_export browser_pilot/table_export_reports \
  scripts/smoke_table_export.py tests/test_table_export.py \
  tests/test_table_extraction.py
```

暂存内容通过 `git diff --cached --check` 和 Gitleaks 检查。验收文件不包含浏览器配置、Cookie、会话状态或本地导出产物。
