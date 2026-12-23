# CI 全绿修复与真实浏览器冒烟验证记录

**验证日期：** 2026 年 12 月 23 日（UTC）
**分支：** `ai/auto-20280206-browser-pilot-ci-root-recovery`
**代码验证基准 `head_sha`：** `3e2e13812d346c8fe488232955f4b4e33b2f0e95`

## 首个有效异常与修复

当前失败配方烟测的首个有效异常来自真实 Chromium 下载场景，而不是断言或工作流配置：

```text
AssertionError: 应记录两个附件：[{'filename': 'report.csv', 'path': 'report.csv', 'bytes': 21, 'status': 'completed'}]
```

复现日志保存在 `$TMPDIR/smoke-download-repeat-1.log`。`smoke_download_results.py` 连续点击两个下载链接时，点击步骤没有声明需要等待浏览器下载事件；在真实浏览器时序下，第二个下载可能在步骤结束前未被收集，导致只记录一个附件。修复在 `scripts/smoke_download_results.py` 的三个下载点击步骤中加入 `expect_download: true`，让正式配方执行入口显式等待下载事件，同时保留原有成功、无下载和失败下载断言。

本次没有修改 `.github/workflows/ci.yml`，仅按工作流顺序做只读审计；没有删除、跳过或削弱任何测试断言。

## 正式入口真实浏览器冒烟

新增 `scripts/smoke_browser_pilot_ci_recovery.py`。脚本在 `$TMPDIR` 创建本地 HTML 服务和临时 YAML 配方，使用正式 `browser-pilot extract` CLI、真实 Chromium 和本地 HTTP 页面完成提取，然后逐字段核对两行结果，并检查 JSON、PNG、Markdown 报告均为非空文件。

实际命令：

```sh
python scripts/smoke_browser_pilot_ci_recovery.py
```

完整终端输出保存在 `$TMPDIR/browser-smoke-output.log`，结果如下：

```text
状态：成功
步骤：2/2
提取数量：2 行
- records：2 行（跳过 0 行）
提取结果：
[
  {
    "item_id": "SKU-1042",
    "title": "本地恢复验证商品",
    "status": "可发货"
  },
  {
    "item_id": "SKU-1043",
    "title": "Chromium 提取完整性检查",
    "status": "待补货"
  }
]
PASS: Chromium + 正式 CLI 已逐字段核对本地 HTML 的 2 行提取结果。
```

该冒烟同时验证正式入口生成 `records.json`、`records.png` 和 `records.report.md`，并在结束时关闭本地 HTTP 服务。脚本不会访问外部网站，也不会把临时页面或浏览器产物写入仓库。

## 测试与工作流命令

### Python 测试

实际命令：

```sh
uv run pytest -q
```

完整输出已在验证轮次中记录；最终结果：

```text
164 passed in 545.31s
```

### 工作流顺序复放

按 `.github/workflows/ci.yml` 的完整顺序在本地执行了全部 45 项命令（包括依赖同步、所有配方/真实 Chromium 烟测、提取检查、下载检查和下载选择测试）。完整逐命令输出保存在 `$TMPDIR/ci-workflow-smokes.log`，末尾结果为：

```text
[41/45] PASS
[42/45] PASS
[43/45] PASS
[44/45] PASS
[45/45] PASS

ALL_WORKFLOW_COMMANDS_PASSED count=45
```

下载修复后的重复真实 Chromium 烟测完整输出分别保存在：

- `$TMPDIR/smoke-download-fixed-repeat-1.log`
- `$TMPDIR/smoke-download-fixed-repeat-2.log`
- `$TMPDIR/smoke-download-fixed-repeat-3.log`
- `$TMPDIR/smoke-download-fixed-repeat-4.log`
- `$TMPDIR/smoke-download-fixed-repeat-5.log`

每次均以 `=== 浏览器下载结果烟测退出码：0 ===` 结束，并核对两个同名下载文件、失败下载记录、脱敏结果和磁盘内容。

## CI 运行标识与证据边界

README 中保留的已知成功运行记录为 **Run `#263` / `51216616489`**，其对应的代码 SHA 是 `23066c0cbdd072a505b87358cf314dc5e1433224`。该运行证明当时提交的工作流结果，不能冒充本次最终 `head_sha` 的远端 Actions 证据。

本次代码验证基准为 `3e2e13812d346c8fe488232955f4b4e33b2f0e95`。本环境中的 `gh` 未登录，尝试查询 GitHub Actions 时返回：

```text
You are not logged into any GitHub hosts.
```

匿名 GitHub API 访问同样受到 HTTP 403 限制，因此无法可靠取得该 SHA 的最终远端 run/job ID、状态或完整日志。本记录只陈述已实际获得的本地证据，不把旧 Run `#263` 当成本次最终 SHA 的 CI 证据；推送后应在具备 GitHub 认证的环境中重新运行并核对必需作业的 `head_sha`。

## 安全与工作区检查

执行了：

```sh
git diff --check
python3 <path-to-desensitize_check.py> "$PWD"
```

脱敏检查结果：`Scanned 359 files | Findings: 0`，并报告 `PASS: 0 forbidden files, 0 sensitive/secret hits`。所有虚拟环境、缓存和烟测产物均位于 `$TMPDIR`，未写入仓库或生产目录。
