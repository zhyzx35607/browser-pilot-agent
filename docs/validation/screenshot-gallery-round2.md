# 截图画廊第二轮验收记录

验收代码基准为 `93d10d98fb5c8cc37740844da1f935cce0e91082`。本轮修复让烟测把登录 Cookie 写入 Browser Pilot 的会话状态文件，并将未登录响应的 HTTP reason phrase 改为 ASCII。此前独立验收在 `1a57fb260d8877e66b2d3b947bdb9c0f3cb1269d` 运行时，登录 Cookie 只存在于内存，进程关闭后没有被 Chromium profile 持久化；复用请求因此得到 401，旧的中文 reason phrase 又触发 `UnicodeEncodeError`。生产的 `save_browser_session` / `open_browser_session` 路径单独复核后，带 Cookie 请求返回 HTTP 200。

## 浏览器验收

独立验收副本安装依赖和 Chromium：

```sh
UV_PROJECT_ENVIRONMENT=/tmp/venv-gallery-acceptance-20261206145404-792931 uv sync --extra dev
UV_PROJECT_ENVIRONMENT=/tmp/venv-gallery-acceptance-20261206145404-792931 uv run playwright install chromium
```

两条命令均退出 `0`；使用 Playwright `1.65.3`。初次运行的实际命令 `UV_PROJECT_ENVIRONMENT=/tmp/venv-gallery-acceptance-20261206145404-792931 uv run python scripts/smoke_screenshot_gallery.py --launch` 退出 `1`，原因是上述 smoke Cookie fixture 未保存状态。修复后，验收工作者将隔离副本更新到验收代码基准，并运行 CI 中的原命令：

```sh
UV_PROJECT_ENVIRONMENT=/tmp/venv-gallery-acceptance-20261206145404-792931 uv run python scripts/smoke_screenshot_gallery.py
```

命令退出 `0`。真实 Chromium 输出显示缺失 URL 的桌面和手机请求均为预期 HTTP 404，保留了 6 张成功截图；脚本核对 6 张全页 PNG、3 个页面标题及原网址、离线画廊布局与图片加载，并点击原图链接打开 PNG。受保护的示例页随后成功生成 2 张截图，输出“已验证本地登录 Cookie 可由截图命令复用”。状态文件仅检查了 Cookie 数量和名称：`1` 个，`gallery-auth`；没有读取或输出 Cookie 值。

另用 `UV_PROJECT_ENVIRONMENT=/tmp/gallery-r2-owner.2vgooy/venv uv run python -` 启动同一示例 handler，并以 `urllib.request` 请求 `/members.html`，捕获并断言 `urllib.error.HTTPError.code == 401`；命令退出 `0`，未出现 `UnicodeEncodeError`。

## 测试、lint 与脱敏

在静态检查工作者的独立副本、验收代码基准上运行：

```sh
GIT_INDEX_FILE=/tmp/gallery-r2-owner.2vgooy/owner.index UV_PROJECT_ENVIRONMENT=/tmp/gallery-r2-owner.2vgooy/venv uv run pytest -q
ruff check browser_pilot/screenshot_gallery scripts/smoke_screenshot_gallery.py --ignore EXE001
ruff check .
GIT_INDEX_FILE=/tmp/gallery-r2-owner.2vgooy/owner.index gitleaks detect --source . --no-banner --redact
gitleaks detect --source docs/validation --no-git --no-banner --redact
python3 -m compileall -q browser_pilot/screenshot_gallery scripts/smoke_screenshot_gallery.py
git diff --cached --check
```

结果依次为：`19 passed in 88.89s`；目标范围 Ruff 通过；全仓 Ruff 退出 `1`、报告 26 项。仓库没有 Ruff 配置，也未在 CI 中运行 lint；全仓结果包含其他现存模块与 smoke 脚本问题，目标画廊模块及本轮 smoke 的目标范围检查通过。`EXE001` 被排除是因为 smoke 由 `uv run python` 调用，文件本身未设置可执行位。完整 Git 历史 Gitleaks 扫描退出 `0`，报告扫描 37 个提交、未发现泄漏；新增验收记录的工作树扫描也无发现。编译检查与 diff whitespace 检查通过。

## 工作树与 Git index 隔离

两位工作者各自在独立 detached worktree 中工作，并显式指定了自己的 index；均在执行前重置到 `93d10d9`。下面记录验收时的 SHA-256；同一工作者的自定义 index 与 worktree index 是不同路径，两个工作者的所有 index 都与主 index 分离。两个 worktree 的两种 index 状态输出均为空，未暂存或提交任何验收产物。

重置命令均显式指定对应 index：

```sh
GIT_INDEX_FILE=/tmp/gallery-r2-owner.2vgooy/owner.index git reset --hard 93d10d9
GIT_INDEX_FILE=/data/factory-workspaces/auto-20270420-browser-screenshot-gallery/.git/worktrees/worktree/index git reset --hard 93d10d9
GIT_INDEX_FILE=/tmp/browser-gallery-acceptance-20261206145404-792931.index git -C /tmp/browser-gallery-acceptance-20261206145404-792931 reset --hard 93d10d9
GIT_INDEX_FILE=/data/factory-workspaces/auto-20270420-browser-screenshot-gallery/.git/worktrees/browser-gallery-acceptance-20261206145404-792931/index git -C /tmp/browser-gallery-acceptance-20261206145404-792931 reset --hard 93d10d9
```

| 工作者 | Worktree | 自定义 index | Worktree index |
| --- | --- | --- | --- |
| 静态检查与 pytest | `/tmp/gallery-r2-owner.2vgooy/worktree` | `/tmp/gallery-r2-owner.2vgooy/owner.index` (`25a7697003e9a64af946d96b3149e561165f26f139d0d962f4a4684497a2f3f2`) | `.git/worktrees/worktree/index` (`25a7697003e9a64af946d96b3149e561165f26f139d0d962f4a4684497a2f3f2`) |
| 真实浏览器验收 | `/tmp/browser-gallery-acceptance-20261206145404-792931` | `/tmp/browser-gallery-acceptance-20261206145404-792931.index` (`3a02258b97f66685e88df375ebfd1baec3c5cf2ff70a75604fbae2f8d27c51ef`) | `.git/worktrees/browser-gallery-acceptance-20261206145404-792931/index` (`96e2a7e6dc40a56c4f60d7f63c8521321a2c6ef69d1ea00b5e8202f5e23fd206`) |

验收时主 index 为 `.git/index`，SHA-256 `996aaf55a6e38d7e76fc7ced7c529395be0ac052a1d697f93c2c0cb6df3a7679`；它的规范路径与上表四个 index 均不同。所有截图、profile 与画廊产物写入被忽略的 `.factory/` 目录。

本轮代码提交只改了 `browser_pilot/screenshot_gallery/command.py` 的 import 排序和 `scripts/smoke_screenshot_gallery.py` 的验收夹具。以初始验收提交 `1a57fb2` 对比本轮代码提交 `93d10d9`，以下表格采集路径的文件名差异为空：

```sh
git diff --name-only 1a57fb260d8877e66b2d3b947bdb9c0f3cb1269d..93d10d98fb5c8cc37740844da1f935cce0e91082 -- browser_pilot/table_editor.py browser_pilot/table_export tests/test_table_extraction.py examples/table_export scripts/smoke_table_export.py
```
