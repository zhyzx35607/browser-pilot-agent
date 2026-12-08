# 分页表格第三轮验收记录

本轮确认已安装的命令行入口可运行，并用真实 Playwright 与 Chromium 执行分页导出浏览器烟测。测试环境位于仓库外的临时目录。

## 命令行入口

环境版本为 Python `3.12.3`、browser-pilot `0.1.0`、Playwright `1.65.3`、Chromium `159.0.8154.6`。通过安装后的 `browser-pilot` 命令行程序直接检查 `table-export` 帮助，命令退出码为 `0`，并列出表格选择器、下一页选择器、页数上限、输出路径和浏览器配置目录等选项。

```sh
/data/factory-tmp/auto-20270501-docforge-csv-template-merge/venv/bin/browser-pilot table-export --help
```

## 真实浏览器烟测与完整测试

以下浏览器烟测实际启动 Chromium，并通过已安装的 `browser-pilot table-export` 入口采集本地示例网页。烟测退出码为 `0`，核对了三页 CSV、单页上限、末页禁用按钮、重复页防护、异步加载及逗号、双引号和换行等 CSV 内容。

```sh
UV_PROJECT_ENVIRONMENT=/data/factory-tmp/auto-20270501-docforge-csv-template-merge/venv \
UV_NO_SYNC=1 \
/data/factory-tmp/auto-20270501-docforge-csv-template-merge/venv/bin/python \
scripts/smoke_table_export.py
```

完整 pytest 套件也已在同一安装环境中运行，`25` 项全部通过，用时 `295.61` 秒。`UV_NO_SYNC=1` 使测试子进程复用已安装的依赖，避免访问包下载服务。

```sh
UV_PROJECT_ENVIRONMENT=/data/factory-tmp/auto-20270501-docforge-csv-template-merge/venv \
UV_NO_SYNC=1 \
/data/factory-tmp/auto-20270501-docforge-csv-template-merge/venv/bin/python \
-m pytest -q --basetemp /tmp/browser-pilot-table-export-round3-pytest-fixed
```
