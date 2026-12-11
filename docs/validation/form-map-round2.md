# 表单字段地图第二轮验收记录

验证日期：2026-12-11。使用仓库本地示例 `examples/form_map/form.html`、真实 Chromium 和 CLI；环境为 Python 3.12.16、Playwright 1.65.3、pytest 8.4.2。

## 指定烟测的实际结果

```sh
timeout --signal=INT --kill-after=10s 90s uv run --extra dev pytest -q tests/test_form_map_smoke.py
```

退出码 `0`，实际输出：

```text
..                                                                       [100%]
2 passed in 15.47s
```

两项测试直接使用真实浏览器，确认申请人标签、文本类型和必填状态，团队下拉框、日期及文本域类型，禁用状态、隐藏字段排除和字段位置；同时确认 CLI 的 `--locate` 输出，以及点击地图字段后页面滚动、控件高亮属性和“已定位并高亮「补充说明」”状态。隐藏 iframe 内的字段未计入清单。未添加 mock 测试。

## 限时 CDP 验证

先限时重跑已有 `.factory/verify_form_map_cdp.py`，未复现退出挂起：点击、滚动、高亮、关闭页面、CLI 退出及外部浏览器复用均通过，最后在旧的 `len(fields) == 11` 断言处失败（退出码 `1`）。本地示例实际包含 10 个可扫描字段；隐藏的 `request_id` 不应计入。

将该验证整理为可重复运行的 `scripts/smoke_form_map_cdp.py`，修正字段数量，每次使用独立临时 profile，并为连接、等待和进程回收设置上限。整理时曾将面板等待缩为 15 秒，实跑触发等待超时，清理正常；诊断运行通过后，将其恢复为原脚本的 30 秒，覆盖 CLI 默认 CDP 连接窗口，并在失败时附上 CLI 输出。最终仍使用外层 90 秒限制。清理采用 terminate、限时 wait、kill 回退，且 CLI 清理失败时仍回收自有 Chromium。产品代码未改动。

```sh
timeout --signal=INT --kill-after=10s 90s uv run python -u scripts/smoke_form_map_cdp.py
```

最终退出码 `0`，实际输出如下（仅将临时绝对路径替换为 `<临时目录>`）：

```text
CDP 扫描 10 个字段、点击滚动高亮、关闭页面退出及外部 Chromium 会话保留均通过
脱敏检查通过：JSON 未导出输入值，临时浏览器配置随烟测清理
页面标题：项目申请表 · 表单地图示例
字段数量：10
field-1  申请人姓名 *  text  必填  位置 (208, 309)
field-2  联系邮箱 *  email  必填  位置 (208, 407)
field-3  所属团队 *  select-one  必填  位置 (208, 504)
field-4  申请预算  number  选填  位置 (208, 596)
field-5  预计开始日期  date  选填  位置 (208, 694)
field-6  审批状态  text  选填  位置 (208, 793)
field-7  普通优先级  radio  选填  位置 (213, 866)
field-8  紧急优先级  radio  选填  位置 (347, 866)
field-9  已阅读申请须知 *  checkbox  必填  位置 (480, 866)
field-10  补充说明  textarea  选填  位置 (208, 1840)
字段清单：<临时目录>/fields.json
```

固定视口为 1100×700。点击前 `scrollY == 0`，点击后 `scrollY > 0`，`#notes` 的高亮属性为 `true`，状态文本匹配。关闭示例页面后 CLI 在 15 秒内以 `0` 退出；外部 Chromium 仍存活，另建页面并读取标题成功。验证脚本最后回收其自行启动的进程和临时目录。

## 脱敏与密钥检查

CDP 验证在邮箱和说明框写入合成哨兵值，断言导出的 JSON 不包含这些值，且各字段均不含 `value` 键。导出仍保留网址、页面标题、标签及 frame URL 等元数据，并不保证对任意页面元数据自动脱敏。浏览器 profile、报告和运行日志位于被忽略的 `.factory/`，不纳入提交。

```sh
gitleaks detect --source . --redact --no-banner
gitleaks protect --staged --redact --no-banner
git diff --check
git diff --cached --check
```

提交前历史扫描实际结果为 `21 commits scanned`、`no leaks found`，退出码 `0`。提交后复扫覆盖 `22 commits`，同样无泄漏。
