# CSV 批量填写表单示例

这个本地示例演示 CSV 列映射、提交前预览、逐行提交和网页反馈记录。表单服务器提供 `/status.json` 提交计数，以及 `/submissions.json` 实际收到的表单数据，可用于核对浏览器提交结果。

在仓库根目录安装依赖并安装 Chromium：

```sh
export UV_PROJECT_ENVIRONMENT="${TMPDIR:-/tmp}/venv"
uv sync
uv run playwright install chromium
```

启动原创本地表单：

```sh
python3 examples/form_fill/server.py
```

首次运行时通过 `/session/start` 建立示例登录状态，并保存到持久化浏览器配置；提交时需复用此配置目录：

```sh
form_profile="results/form-fill-profile"
uv run browser-pilot inspect-form http://127.0.0.1:8765/session/start \
  --output results/form-fields.json --profile "$form_profile"
```

`sample.csv` 提供三条示例数据，项目类型和优先级使用表单上显示的中文选项文字，通知列用 `yes` 或 `no` 表示是否勾选。`mapping.json` 将 CSV 标题映射到页面字段的 `name`；映射值也可以使用字段 ID 或可见字段标签。先只预览映射后的值，不会打开浏览器或提交：

映射文件是 JSON 对象，键为 CSV 表头，值为网页字段。例如，`"姓名": "full_name"` 会把 CSV 的“姓名”列填入表单中 `name="full_name"` 的控件。若 CSV 表头已与网页字段名称一致，可省略 `--mapping`。

```sh
uv run browser-pilot form-fill-batch http://127.0.0.1:8765/ \
  --csv examples/form_fill/sample.csv \
  --mapping examples/form_fill/mapping.json \
  --profile "$form_profile" --out results/form-fill-batch
```

确认预览内容后，添加 `--execute`，浏览器会逐行填写并提交。每行结果会记录状态和网页反馈，提交失败的行也会保留在报告中：

```sh
uv run browser-pilot form-fill-batch http://127.0.0.1:8765/ \
  --csv examples/form_fill/sample.csv \
  --mapping examples/form_fill/mapping.json \
  --profile "$form_profile" --execute --out results/form-fill-batch
```

逐行报告写入 `results/form-fill-batch/form-fill-report.json`，其中保留原始 CSV 值、字段匹配、网页反馈和失败原因。整理失败行时，将报告中的原始值复制到新的 CSV 后可以再次运行相同命令补交。

核对服务端实际收到的三条记录：

```sh
curl -s http://127.0.0.1:8765/status.json
curl -s http://127.0.0.1:8765/submissions.json
```

`sample.json` 仍可用于单条记录的 `fill-form` 人工检查流程。批量命令沿用 Browser Pilot 的持久化 Chromium 配置，可通过 `--profile` 指定配置目录，也可设置 `BROWSER_PILOT_PROFILE`。只对自己有权访问并提交数据的网页运行命令。
