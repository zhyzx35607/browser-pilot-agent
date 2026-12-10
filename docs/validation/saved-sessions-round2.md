# 已登录浏览器会话第二轮验收

验收基准为 `6a6863b`，日期为 2026-12-10。代码无需修复；本轮补充了真实 Chromium 端到端验收记录。

## Chromium 端到端验证

使用项目锁定依赖安装环境并完成 Chromium 安装，命令均退出 `0`：

```sh
uv --cache-dir /tmp/browser-pilot-uv-cache sync --extra dev
uv --cache-dir /tmp/browser-pilot-uv-cache run playwright install chromium
```

共享 uv 缓存首次写入时发生路径重命名错误；切换到独立临时缓存后安装成功。之后运行 README 中的真实浏览器烟测，退出 `0`：

```sh
xvfb-run -a uv --cache-dir /tmp/browser-pilot-uv-cache run python scripts/smoke_saved_sessions.py
```

烟测通过 headed Chromium 手工登录并保存会话，确认状态文件权限为 `0600`、保存和列表的 UTC 时间一致；通过 YAML 配方和 `session load` 分别恢复 HttpOnly 登录 Cookie；删除会话后列表为空；随机 Cookie 值没有出现在 CLI 输出中。临时站点和浏览器配置均在脚本使用的临时目录中自动清理。

## 敏感信息与测试

```sh
gitleaks detect --source . --no-banner --redact
```

Gitleaks 扫描 21 个提交并报告 `no leaks found`，退出 `0`。全量 `uv --cache-dir /tmp/browser-pilot-uv-cache run pytest -q` 运行约 4 分 28 秒后被手动中断，当时 12 项通过；中断发生在无关的表单填写测试进入 Playwright 时。该结果不影响以上专门覆盖会话保存与恢复的真实浏览器烟测。
