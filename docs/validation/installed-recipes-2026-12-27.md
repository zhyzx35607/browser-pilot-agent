# 已安装配方与网页提取恢复审计（2026-12-27）

## 范围与结论边界

- 本地工作分支为 `ai/auto-20261223-browser-installed-recipe-recovery`；本次基线提交为 `0f96aeab83029c009cae998910f8e44726b1efbf`。
- 远端审计只读取公开 GitHub Actions 页面和公开 Git 引用；未使用凭据、未推送、未修改工作流或门禁。
- 下文将“历史远端失败”与“本次本地已安装基线”分开。历史日志不可读，不能用本地新发现的问题替代历史失败的首个异常，也不能把历史成功当作本次最终提交的检查通过。
- 时间均为 UTC。分支名称中的日期不等同于运行时间；例如名称含 `20280206` 的分支，以下运行实际发生在 **2026-12-23**。

## 近期远端失败审计

来源为[公开 Actions 列表](https://github.com/zhyzx35607/browser-pilot-agent/actions)及[失败筛选列表](https://github.com/zhyzx35607/browser-pilot-agent/actions?query=is%3Afailure)，本次审计日期为 2026-12-27。三次运行均使用 `.github/workflows/ci.yml`，状态为 completed / failure。

| CI / 运行时间 | Run / job | 分支 | 页面关联提交 | 可见首条步骤级错误 | 步骤内部首条命令与异常 |
| --- | --- | --- | --- | --- | --- |
| #265 / 2026-12-23 04:28:06 | [51247177569](https://github.com/zhyzx35607/browser-pilot-agent/actions/runs/51247177569) / [158297492003](https://github.com/zhyzx35607/browser-pilot-agent/actions/runs/51247177569/job/158297492003) | `ai/auto-20280206-browser-pilot-ci-root-recovery`，PR #123 synchronize | `0e57d501ee4f9b91c3d7edaf4f05d0f2f127730c` | 步骤退出码 1 | 未取得日志，未知 |
| #262 / 2026-12-22 18:13:13 | [51132991073](https://github.com/zhyzx35607/browser-pilot-agent/actions/runs/51132991073) / [157908372357](https://github.com/zhyzx35607/browser-pilot-agent/actions/runs/51132991073/job/157908372357) | `ai/auto-20261222-browser-pilot-input-replay-complet`，PR #121 synchronize | `e84112eb48d4d60cffd12aca47461d9c62b21124` | 步骤退出码 2 | 未取得日志，未知 |
| #250 / 2026-12-21 18:48:57 | [50873343318](https://github.com/zhyzx35607/browser-pilot-agent/actions/runs/50873343318) / [157025675632](https://github.com/zhyzx35607/browser-pilot-agent/actions/runs/50873343318/job/157025675632) | `ai/auto-20261222-browser-paginated-table-csv` | 仅取得短 SHA `7aa6040`，完整 `head_sha` 未核验 | 步骤退出码 1 | 未取得日志，未知 |

这里记录的是公开页面关联的提交，不把 PR 的 head SHA、合并测试 SHA 或当前同名分支 SHA 混为一谈；本次未通过 REST 运行详情进一步核验其 `head_sha` 字段。

公开注释还显示三次均有后续 checkout 清理错误：`git` 退出码 128。该错误发生在清理阶段，**不能据此认定它是配方或提取失败的根因**。步骤级退出码也不足以判定失败属于依赖安装、配方解析、浏览器启动、提取内容还是导出断言。

### 权限与网络限制

- 公开运行页面显示 `Sign in to view logs`；未取得上述失败步骤的内部输出，不能报告第一条实际失败子命令、堆栈或异常类型。
- 本次未认证 REST 请求返回 HTTP 403，响应说明为 API rate limit exceeded，`x-ratelimit-remaining: 0`。这与“仓库日志本身已被证明不存在”不是同一结论。
- 后续只读提交页面请求出现连接超时（curl 退出码 28），未能补齐 #250 的完整 SHA；没有将超时写成运行失败原因。
- 尚无足够证据证明当前本地 `.github/workflows/ci.yml` 与上述每个失败提交的工作流逐字相同；历史命令顺序须以对应运行的工作流快照或有效日志为准。

### 成功对照不替代失败归因

- 同一 PR #123 分支的 [CI #264 / 51227303896](https://github.com/zhyzx35607/browser-pilot-agent/actions/runs/51227303896)（2026-12-23 02:21:54）和 [CI #263 / 51216616489](https://github.com/zhyzx35607/browser-pilot-agent/actions/runs/51216616489)（2026-12-23 01:15:56）显示 success；后续 #265 仍是 failure，不能用前两次成功覆盖。
- [main 对照运行 51026430480](https://github.com/zhyzx35607/browser-pilot-agent/actions/runs/51026430480) 于 2026-12-22 09:49:11 为 `0f96aeab83029c009cae998910f8e44726b1efbf` 显示 success。只读远端引用核对也得到该 main SHA，但这不证明本次尚未提交修改的必需检查通过。
- [旧审计](extract-ci-recovery-2026-12-16.md)中的 `49380757253`、`49367899883`、`49354971087` 保留为历史记录，不冒充最近失败；其中无法读取内部日志的限制仍然保留。历史成功 `49540380873` 同样不能解释上述失败根因。

## 本次本地已安装基线

以下是独立于远端失败日志的本地复现，不声称它就是 #265、#262 或 #250 的原始 CI 根因。

- 基线为 `0f96aeab83029c009cae998910f8e44726b1efbf`，先构建 wheel，再安装到临时虚拟环境 `$TMPDIR/baseenv-repro`。
- 已核对导入位置在该虚拟环境的 `site-packages/browser_pilot`，而非从工作树直接导入。
- 已核对三个内置 YAML 存在于 wheel，因此此处不能归因为“配方未打包”。
- 从工作树外、名称含中文和空格的目录调用正式安装入口：

  ```sh
  "$TMPDIR/baseenv-repro/bin/browser-pilot" run recipes/collect-links.yaml --url about:blank --out results
  ```

- 退出码为 **2**；首个有效错误是 `[Errno 2] No such file or directory: 'recipes/collect-links.yaml'`。这证明该基线安装入口在外部工作目录处理此配方路径失败；尚不能仅凭该条错误认定所有配方、所有路径形式或全部 `extract` 调用都失败。
- 先前缺少必需 `--out` 的 `extract` 调用不是有效业务复现，不计入提取成功或失败结论。正确参数下的提取复验、修复后安装验收及最终提交检查，应以实际后续输出另行记录。

## 尚待完成的最终验收

- 补充修复后的已安装入口验证，包括工作树外中文与空格目录、实际导入位置、完整 CLI 参数及导出内容断言。
- 如能获得授权日志，再补充历史失败步骤内部第一条有效异常；在此前保持“未知”，不猜测根因。
- 本记录未声称当前分支最终 SHA 已完成 GitHub Actions 必需检查；无检查、取消、等待、超时及历史成功均不等于最终通过。
