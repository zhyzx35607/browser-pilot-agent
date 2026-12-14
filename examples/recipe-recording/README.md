# 录制并重放本地网页操作

本示例使用静态 HTML 表单练习 Browser Pilot 的命名配方录制与重放。表单提交只在当前页面显示确认信息，不会向服务器发送字段，也不会把内容写入文件、Cookie 或浏览器存储。请仍使用虚构数据：录制的输入值会保存到配方 JSON 中。

## 准备并启动示例

在仓库根目录安装项目依赖并下载 Chromium（如已完成，可跳过）：

```sh
uv sync
uv run playwright install chromium
```

在一个终端从仓库根目录启动仅绑定本机回环地址的静态服务器：

```sh
python3 -m http.server 8765 --bind 127.0.0.1 \
  --directory examples/recipe-recording
```

保持服务器运行。在另一个仓库根目录终端打开真实 Chromium 并开始录制：

```sh
uv run browser-pilot recipe record 表单演示 http://127.0.0.1:8765/ \
  --profile ./browser-profile
```

浏览器默认显示窗口。依次填写主题和说明、选择类别并提交；编辑面板会捕获操作步骤。点击面板中的“停止录制”后，可查看或修改步骤 JSON，也可删除不需要的步骤，然后点击“保存配方”。关闭浏览器或在录制终端按 `Ctrl+C` 也会自动保存步骤。面板中的快捷键可添加截图、等待、验证或提取文本步骤。

配方以 JSON 保存到指定配置目录的 `recipes/` 子目录。运行 `recipe show` 检查实际步骤和选择器：

```sh
uv run browser-pilot recipe show 表单演示 --profile ./browser-profile
```

若需编辑配方中的选择器或输入值，可在面板直接编辑步骤 JSON，或根据 `recipe show` 中的步骤编号使用 `recipe edit`。例如，主题输入框的 CSS 选择器为 `#topic`。可将 `fill` 或 `select` 步骤的 `value` 改为 `{{param:主题}}`，然后用 `--param` 在运行时提供替换值。

## 重放和检查结果

命名配方默认无头重放，执行产物放在 `--out` 指定目录：

```sh
uv run browser-pilot recipe run 表单演示 \
  --profile ./browser-profile --out ./results/recipe-recording
```

需要观察重放过程时添加 `--headed`：

```sh
uv run browser-pilot recipe run 表单演示 \
  --profile ./browser-profile --out ./results/recipe-recording --headed
```

成功运行后检查 `results/recipe-recording/report.md` 和终端中的逐步执行结果。若失败，查看 `failure.report.md` 中的失败步骤和错误信息；存在 `failure.png` 时，也可打开它检查失败时页面状态。更换示例端口后，若配方中的导航步骤记录了旧地址，请重新录制，或按需编辑导航步骤。

## 常见问题

- **无法打开示例页：** 确认静态服务器仍在运行，并使用 `http://127.0.0.1:8765/`。若端口已被占用，为服务器和录制命令同时换成同一个端口。
- **点击或填写步骤失败：** 用 `recipe show` 检查步骤顺序及 CSS 选择器；确认 `fill` 指向输入框、`select` 指向下拉框、`click` 指向提交按钮。此页面对应控件为 `#topic`、`#category`、`#details` 和 `#submit`。编辑后再次重放。
- **提交后找不到确认信息：** 确认重放包含提交按钮的 `click` 步骤，并且前面的必填字段已填写；确认信息应显示在表单下方。
- **配方找不到：** `record`、`show` 和 `run` 使用相同的 `--profile ./browser-profile`，或都设置相同的 `BROWSER_PILOT_PROFILE`。配方保存在该配置目录下的 `recipes/` 中。
- **分享或清理配方：** 配方文件包含录制时输入的值。分享前检查并替换敏感内容；无需保留时可运行 `uv run browser-pilot recipe delete 表单演示 --profile ./browser-profile` 删除。
