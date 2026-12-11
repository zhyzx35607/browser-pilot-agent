# 录制并重放网页表单

这个本地示例站接收项目申请表单，并把收到的字段保存到 `results/recorder-fixture/submission.json`。服务只用 Python 标准库并绑定到本机回环地址。

先安装 Browser Pilot 和 Chromium（已安装可跳过）：

```sh
export UV_PROJECT_ENVIRONMENT="${TMPDIR:-/tmp}/venv"
uv sync
uv run playwright install chromium
```

在一个终端启动示例站：

```sh
python3 examples/recorder/server.py
```

在另一个终端用统一的浏览器配置目录录制配方。录制会启动可见 Chromium，并在网页旁打开步骤面板：

```sh
export BROWSER_PILOT_PROFILE="./browser-profile"
uv run browser-pilot recipe record 表单申请 http://127.0.0.1:8765/
```

在网页中填写姓名、邮箱、类别和详情，然后点击“提交申请”。确认页显示提交内容后，将鼠标悬停在内容上并按 `Ctrl+Alt+Shift+E`，把文本提取步骤加入配方。步骤面板中的各项配置可直接编辑，也可删除不需要的步骤。要让运行时接收新值，将对应输入步骤的 `value` 改为参数表达式；例如姓名改为 `{{param:姓名}}`，详情改为 `{{param:详情}}`。保存后关闭浏览器。

查看已保存配方和步骤：

```sh
uv run browser-pilot recipe list
uv run browser-pilot recipe show 表单申请
```

使用另一组字段重新运行，并覆盖起始网址。`--param` 可以重复指定：

```sh
uv run browser-pilot recipe run 表单申请 \
  --url http://127.0.0.1:8765/ \
  --param 姓名="林青" \
  --param 邮箱=lin@example.test \
  --param 类别=research \
  --param 详情="由已保存配方重复提交的申请。" \
  --out examples/recorder/results
```

终端会显示每一步的执行结果，输出目录会保存运行报告；示例站的 `results/recorder-fixture/submission.json` 则记录服务器实际收到的字段。检查完可删除配方：

```sh
uv run browser-pilot recipe delete 表单申请
```

命名配方保存在浏览器配置目录的 `recipes/` 子目录中。也可在每条 `recipe` 命令上使用 `--profile ./browser-profile` 指定相同目录。旧式可编辑 YAML 录制仍可使用 `browser-pilot record URL --output recipe.yaml`，并通过 `browser-pilot run recipe.yaml` 执行。
