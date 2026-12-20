# 分页表格 CSV 提交审查材料

## 目标提交

- 完整补丁：[`target-5bf0502.patch`](target-5bf0502.patch)，对应提交 `5bf0502d20d5118e6d577a0acd198a5f6570503e`。
- 补丁 SHA-256：`49234f31a3e35ababfbbd8438d4785c6fb4a31761ba376de33bd94f6769748e6`；该文件与 `git show --format=fuller --binary 5bf0502` 字节一致。

## 验证结果

- 本机按 `.github/workflows/ci.yml` 的完整命令链回放通过；pytest 为 `161 passed`，最终 `CI_REPLAY_EXIT_CODE=0`。
- 分页表格正式 CLI 烟测通过，`SMOKE_EXIT_CODE=0`；[`formal-command.log`](formal-command.log) 记录了执行命令和结果。命令用 `env -u` 移除常见模型服务密钥变量，日志不含密钥值。
- 每个场景的正式 CLI 命令、标准输出和标准错误分别保存在 `commands/`、`stdout/` 和 `stderr/`。
- `gitleaks detect --source . --no-git --redact --no-banner` 扫描通过，未发现密钥；除需逐字保留哈希的完整补丁文件外，其余新增材料通过 `git diff --cached --check`。

## 关键证据

- **跨页重复行保留**：[`csv/repeated-row-across-pages.csv`](csv/repeated-row-across-pages.csv) 中 `REP-001` 出现两次，分别保留第一页和第二页来源；真实页面截图为 [`screenshots/duplicate-page-1.png`](screenshots/duplicate-page-1.png) 和 [`screenshots/duplicate-page-2.png`](screenshots/duplicate-page-2.png)。
- **中文及 CSV 转义**：[`csv/complete-three-pages.csv`](csv/complete-three-pages.csv) 展示中文内容、逗号字段、引号转义和带换行字段；[`stdout/complete-three-pages.txt`](stdout/complete-three-pages.txt) 为对应 CLI 输出。
- **最大页数提示**：[`stdout/two-page-limit.txt`](stdout/two-page-limit.txt) 明确报告已达到两页上限且可能仍有后续页；[`csv/two-page-limit.csv`](csv/two-page-limit.csv) 仅含前两页数据。
- **找不到表格时失败关闭**：[`commands/missing-table-selector.txt`](commands/missing-table-selector.txt) 是正式调用；烟测验证退出码为 `2`，[`stderr/missing-table-selector.txt`](stderr/missing-table-selector.txt) 保留错误信息，标准输出为空，且没有生成 `missing-table-selector.csv` 或对应摘要文件。

## 脱敏范围

日志中的项目路径、临时产物目录和动态端口已替换为占位符；Chromium 配置目录在每次命令结束后删除，仓库不包含配置目录内容。
