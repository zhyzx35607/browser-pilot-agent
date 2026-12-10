# CSV 批量填写表单示例

这个原创本地示例演示如何把 CSV 列映射到网页表单，先预览填写内容，再通过现有 Playwright 浏览器会话逐行提交。每行的提交状态和网页反馈会保存到 JSON 报告中；本地服务还提供实际收到的数据，便于核对。

在仓库根目录安装项目依赖并安装 Chromium：

```sh
export UV_PROJECT_ENVIRONMENT="${TMPDIR:-/tmp}/venv"
uv sync
uv run playwright install chromium
```

在一个终端启动本地表单站点：

```sh
python3 examples/form_fill/server.py
```

在另一个终端建立示例登录状态。访问 `/session/start` 会设置本地 Cookie 并跳转到表单；后续命令复用同一配置目录：

```sh
form_profile="results/form-fill-profile"
uv run browser-pilot inspect-form http://127.0.0.1:8765/session/start \
  --output results/form-fields.json --profile "$form_profile"
```

`sample.csv` 包含三条记录，`mapping.json` 将 CSV 表头映射到表单字段的 `name`。映射值也可以是字段 ID、可见标签或 CSS 选择器；省略 `--mapping` 时，程序会尝试按 CSV 列名匹配表单字段。下拉框和单选框可使用选项值或页面上显示的文字。

先预览 CSV。默认模式只读取并显示列映射及逐行数据，不会打开浏览器或提交：

```sh
uv run browser-pilot form-fill-batch http://127.0.0.1:8765/ \
  --csv examples/form_fill/sample.csv \
  --mapping examples/form_fill/mapping.json \
  --profile "$form_profile" --out results/form-fill
```

检查预览内容后，添加 `--execute` 逐行填写并提交：

```sh
uv run browser-pilot form-fill-batch http://127.0.0.1:8765/ \
  --csv examples/form_fill/sample.csv \
  --mapping examples/form_fill/mapping.json \
  --profile "$form_profile" --execute --out results/form-fill
```

终端会显示每行状态和网页反馈。`results/form-fill/form-fill-report.json` 保存每行原始 CSV 值、字段匹配、提交结果、网页反馈和失败原因；部分行失败时，其他行仍会继续处理，命令以非零状态退出。要补交失败记录，可将报告中对应行的原始值整理到新的 CSV，再用相同的映射和配置目录运行。

样例数据全部提交成功时，终端会显示三行 `已提交（submitted）`，反馈依次为“提交成功：林晓雨，需求已记录”“提交成功：周明，需求已记录”和“提交成功：陈安，需求已记录”。服务器仅在当前进程内保留提交记录；重启服务器会清空记录，不会将表单数据写入文件。

核对示例服务器实际收到的数据：

```sh
curl -s http://127.0.0.1:8765/status.json
curl -s http://127.0.0.1:8765/submissions.json
```

`sample.json` 可用于单条记录的 `form-fill` 人工检查流程。批量命令也可用 `--headed` 显示 Chromium 窗口；登录页面应使用自己有权访问并提交数据的账户。
