# 录制、导出并重放网页操作

本示例使用仓库自带的本地项目申请表，演示如何在真实 Chromium 中录制操作、编辑配方、预览并导出 Playwright Python 脚本，以及查看逐步运行结果和截图。示例服务器绑定到本机回环地址，收到的表单字段写入 `results/recorder-fixture/submission.json`。

在仓库根目录安装依赖并下载 Chromium：

```sh
export UV_PROJECT_ENVIRONMENT="${TMPDIR:-/tmp}/venv"
uv sync
uv run playwright install chromium
```

## 录制并保存配方

在一个终端启动本地示例表单：

```sh
python3 examples/recorder/server.py
```

在另一个终端启动真实浏览器并开始录制。相同的 `--profile` 目录用于保存命名配方和浏览器会话：

```sh
uv run browser-pilot recipe record 表单申请 http://127.0.0.1:8765/ \
  --profile ./browser-profile
```

在浏览器中依次填写姓名、邮箱、类别和详情，然后提交表单。页面旁的编辑面板会逐步显示导航、点击、输入和选择操作。快捷键 `Ctrl+Alt+Shift+S` 添加截图步骤，`Ctrl+Alt+Shift+W` 添加等待步骤，`Ctrl+Alt+Shift+A` 添加验证步骤，`Ctrl+Alt+Shift+E` 提取鼠标悬停或当前聚焦元素的文本。可以在面板中修改步骤 JSON 或删除步骤，点“保存配方”保存；关闭浏览器窗口或在终端按 `Ctrl+C` 也会自动保存。

查看步骤并修改第 2 步的选择器和姓名值。步骤编号从 1 开始，可先运行 `recipe show` 查看实际步骤顺序：

```sh
uv run browser-pilot recipe show 表单申请 --profile ./browser-profile
uv run browser-pilot recipe edit 表单申请 \
  --set '2.selector=input[name="name"]' \
  --set '2.value=林青' \
  --profile ./browser-profile
```

`recipe edit` 修改命名配方并立即保存。需要在多次运行中替换输入内容时，可把 `fill` 或 `select` 步骤的 `value` 改为 `{{param:变量名}}`，然后在 `recipe run` 中用一个或多个 `--param 变量名=值` 传入本次值。

## 预览、导出并运行脚本

省略 `--out` 时，`recipe script` 会把脚本打印到终端，便于检查。指定路径会保存为可独立运行的 Playwright Python 脚本：

```sh
uv run browser-pilot recipe script 表单申请 --profile ./browser-profile
uv run browser-pilot recipe script 表单申请 \
  --profile ./browser-profile --out examples/recipe_recorder/表单申请.py
uv run python examples/recipe_recorder/表单申请.py
```

导出脚本使用配方里保存的选择器和值。修改运行内容后，先用 `recipe edit` 更新命名配方，再重新导出。脚本会在当前目录的 `results/` 中保存操作截图和提取结果，并在终端逐步显示执行状态。

## 运行仓库中的 YAML 示例

`form_submission.yaml` 展示了导航、填写、选择、点击、等待、验证和截图步骤。启动示例表单后，可直接运行该配方：

```sh
uv run browser-pilot run examples/recipe_recorder/form_submission.yaml \
  --out results/recipe-recorder
```

终端会显示每一步的执行结果。运行报告保存在 `results/recipe-recorder/report.md`，截图保存在 `results/recipe-recorder/form-submission.png`，本地表单服务器收到的字段保存在 `results/recorder-fixture/submission.json`。运行完成后可查看报告、截图和服务端回执。

命名配方还可通过 `recipe list` 查看，通过 `recipe run 表单申请 --profile ./browser-profile` 重放，或用 `recipe delete 表单申请` 删除。每条 `recipe` 命令均可通过 `--profile` 指定配方和会话所在目录。
