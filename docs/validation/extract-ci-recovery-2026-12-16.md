# 网页提取 CI 恢复验收记录

## 历史失败审计

- 公开可见的失败运行：`49380757253`（SHA `eecde1d3f4b809d6400d0e94f263927151229dd4`，job `151978462704`）、`49367899883`（SHA `2016384f682b7179d25afe24941eccdc149d2e17`，job `151932497432`）、`49354971087`（SHA `efac1fa3ef334a3545f600b8df350d101661dc0c`，job `151886171553`）。
- 三次均显示 `.github/workflows/ci.yml` 的 `Test recipes and browser-pilot extract smoke` 步骤退出码 1；随后 checkout 清理阶段另有 git exit 128。公开注释只暴露步骤级错误和清理告警。
- 公开 job 页面要求登录后查看日志；本次日志 API 请求返回 HTTP 403，响应为 API 速率限制耗尽，未能取得步骤内部输出。因此具体失败命令及根因均未证实，无法判断属于浏览器依赖、配方解析、提取内容还是 CLI 输出；不得将 checkout 清理告警视为提取失败根因。
- 可见成功对照为 Run `49540380873`（SHA `dfe4f23902b5b28ff7d29765d10d14c4fb5eb17e`，2026-12-15）。成功对照不是历史失败原因的证据。
- 原失败检查执行该工作流同名步骤中的命令块：依赖同步和 Chromium 准备；`smoke_action_recorder.py`、`smoke_recipe_replay.py`、`smoke_recipe_failure_scene.py`、`smoke_saved_sessions.py`、`smoke_responsive_previews.py`、`smoke_screenshot_gallery.py`、`smoke_visual_compare.py`、`smoke_screenshot_compare.py`、`smoke_accessibility_report.py`、`smoke_annotated_capture.py`；全量 pytest；`smoke_session_bookmarks.py`、`smoke_page_compare.py --launch`；`browser-pilot extract examples/table_recipe.yaml --out "${TMPDIR:-/tmp}/products.csv"` 及 CSV/PNG 非空断言；`smoke_extract_recovery.sh`、`smoke_extract_ci_recovery.py`、`smoke_table_export.py`、`smoke-form-fill.py`、`smoke-page-watch.py`、`smoke-linked-downloads.py`、`tests/test_download_selection.py` 和 `smoke-download-collector.py`。准确命令仍以失败提交中的 `.github/workflows/ci.yml` 为准；受限日志不支持判断其中哪条首先失败。

## 本地复现与修复验收

本次在 `ai/auto-20261225-browser-extract-ci-recovery` 上以本地 HTTP 页面和预装 Playwright Chromium 运行正式 CLI。脚本先用 Playwright 核验页面标题、链接、滚动后加载的内容、控制台错误、页面异常和 HTTP 5xx，再以正式 CLI 执行普通及懒加载配方的 `recipe replay` 和 `extract`，逐字段比较标题、正文、来源 URL 与两个 CLI 导出的 JSON。

在已同步依赖的环境中运行（本次实际执行）：

```sh
PATH="${TMPDIR:-/tmp}/venv/bin:$PATH" \
PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$HOME/.cache/ms-playwright}" \
python3 scripts/smoke_extract_ci_recovery.py
```

`uv run playwright install --with-deps chromium` 是冷机器/CI 的浏览器准备命令；已有可启动浏览器时无需重复下载。本地完整 CI 命令清单见根 `README.md` 的“完整本地验证”章节。该清单执行除浏览器安装下载外的工作流检查，并复用已有 Chromium；它不能替代 GitHub 上最终提交 SHA 的必需检查。

脱敏运行记录：Playwright Chromium 核对了标题、正文、链接和滚动加载内容；正式 CLI 对普通配方及懒加载配方分别执行 `recipe replay` 和 `extract`，四条命令均退出码 0，结果分别为 1 行与 3 行。导出字段（标题、正文、来源网址）逐项匹配，两个命令的 JSON 结果一致；标准错误均为空。最终输出为 `已通过真实 Chromium 核对配方回放与 extract 的标题、正文和来源网址。`。脚本隐藏工作区、临时目录、用户目录、CLI 路径和本地测试 URL；本记录不保存动态端口或个人路径。
