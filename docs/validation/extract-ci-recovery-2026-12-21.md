# 提取 CI 失败复核（2026-12-21）

## 结论

本次复核没有确认提取回归，也没有声称修复失败运行。失败步骤的首个有效异常未能从公开日志取得；本地项目环境同步又因离线缓存缺少 `hatchling` 失败，因此本轮不能完成真实 CLI 烟测、配方测试或全量 pytest。等待取得完整 CI 日志和可用依赖环境后再判断根因。

## 失败运行

- 运行：[CI Run #250](https://github.com/zhyzx35607/browser-pilot-agent/actions/runs/50873343318)
- 失败提交：`7aa60404c96d3776f5ec4380cfaf19732ccb171f`
- 失败 job：`test`；工作流步骤：`Test recipes and browser-pilot extract smoke`
- 公开 job 页面只报告 `Process completed with exit code 1`，未显示该 shell 步骤中最先失败的具体命令或异常。
- `gh auth status` 退出码为 `1`（未登录）；运行日志 API 返回 HTTP `403`（`Must have admin rights to Repository`）。因此首个有效异常未知，无法将它映射到某项代码修复。
- job 页面另有 checkout 清理阶段的 Git exit `128` 和 Node.js 20 弃用告警；它们不是可用证据，不能据此解释主测试步骤失败。

## 当前代码与验证

当前分支为 `ai/auto-20261222-browser-extract-ci-recover`，复核时 `HEAD` 为 `d301c04474b4e82ae05b48d4ec8a30f1505939f2`。该树已有文章提取配方、正式 `extract` CLI、真实 Chromium 本地 HTTP 烟测及对应测试；本次未发现可据以修改的提取根因。

| 命令或检查 | 结果 |
| --- | --- |
| 脱敏扫描（goal-runner 提供的 `desensitize_check.py`，目标为当前仓库） | 退出码 `0`；扫描 356 个文件，0 个敏感命中 |
| `TMPDIR="$PWD/.tmp-ci" UV_PROJECT_ENVIRONMENT="$PWD/.tmp-ci/venv" UV_CACHE_DIR="$PWD/.tmp-ci/uv-cache" UV_OFFLINE=1 uv sync --extra dev` | 退出码 `1`；离线缓存未找到构建依赖 `hatchling` |
| `uv run python -m playwright install chromium` | 未运行；项目同步未完成，且复用已缓存 Chromium，避免重复下载 |
| `uv run python scripts/smoke_browser_extract_ci_recovery.py` | 未运行；项目依赖未安装，不能通过系统 Python 替代项目环境 |
| 工作流中的配方测试、`browser-pilot extract` 冒烟和 `uv run pytest -q` | 未运行；受上述项目依赖缺失阻断 |
| 最终 `HEAD` 的 GitHub 必需检查 | 未确认；当前提交尚无可核验的完整 head-SHA 检查数据，且 GitHub CLI 未认证 |

上述未运行项不是通过项。修复准入仍要求先读取 Run #250 完整日志，按首个有效异常做最小修复，再在项目环境中运行工作流原有命令，并核验最终完整 `HEAD` 上所有必需检查均为 `success`。
