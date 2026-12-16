# 分页表格第三轮验收记录

本轮在当前工作区重新验证 `table-export` 命令行入口和真实 Chromium 分页采集，并记录可在仓库根目录复现的命令。验证日期为 2026-12-08。

## 命令行入口

环境版本为 Python `3.11.18`、browser-pilot `0.1.0`、Playwright `1.65.3`、Chromium `159.0.8154.6`。通过已安装的 `browser-pilot` 命令检查子命令帮助，命令退出码为 `0`，参数占位符以简体中文显示，列出表格选择器、下一页选择器、页数上限、CSV 输出路径和浏览器配置目录。

```sh
uv run --offline browser-pilot table-export --help
```

## 真实浏览器烟测

以下烟测实际启动 Chromium，通过安装后的 `browser-pilot table-export` 入口访问仓库内的三页中文示例站。命令退出码为 `0`，终端输出如下。

```sh
uv run --offline python scripts/smoke_table_export.py
```

```text
表格导出烟测通过：已用真实 Chromium 验证三页、单页、末页禁用按钮、重复页防护、异步加载、提交按钮拦截及 CSV 特殊字符。
```

烟测检查了三页共 7 条记录、单页上限、末页禁用按钮、重复页停止、异步加载稳定后采集、提交按钮拦截，以及中文、空单元格、逗号、双引号和单元格换行。它逐字段读取 CSV，并核对采集说明中的页数、行数及停止原因。烟测临时生成的 CSV、说明文件和浏览器配置均放在系统临时目录中。

## 自动测试与代码检查

分页导出及表格提取测试均通过，共 `4` 项，用时 `68.98` 秒。

```sh
uv run --offline --extra dev pytest -q \
  --basetemp /tmp/browser-pilot-table-export-round3-pytest-rerun \
  tests/test_table_export.py tests/test_table_extraction.py
```

Ruff 检查通过。

```sh
uv run --offline --extra dev ruff check \
  browser_pilot/table_export browser_pilot/table_export_reports \
  scripts/smoke_table_export.py tests/test_table_export.py \
  tests/test_table_extraction.py
```

暂存内容通过 `git diff --cached --check` 和 Gitleaks 检查。验收文件不包含浏览器配置、Cookie、会话状态或本地导出产物。

## 补充：实际 CLI 三页采集结果（2026-12-09）

本次重新启动本地三页示例站，并通过已安装的 `browser-pilot table-export` CLI 和真实 Chromium 采集。示例站分配的地址为 `http://127.0.0.1:39283/page-1.html`。CLI 命令退出码为 `0`：

```sh
printf '\n' | uv run --offline browser-pilot table-export \
  http://127.0.0.1:39283/page-1.html \
  --table-selector '#orders' --next-selector '#next-page' \
  --max-pages 10 --out /tmp/table-export-round3-cli/orders.csv --headless
```

运行前，默认 Browser Pilot 配置目录及其中的 `storage-state.json` 已存在；本次没有创建临时配置目录。CLI 通过持久化 Chromium profile 复用了已有会话状态，并在关闭时保存状态。示例站不需要认证，因此没有触发登录流程；本地示例无法验证该登录态是否有效。浏览器打开指定的第一页、展示预览后，采集只点击 `#next-page` 两次；没有点击表格单元格、表单或提交控件。下一页选择器只允许明确标注为下一页的控件，提交控件会被拒绝。

CLI 的实际预览、页级进度和结束说明如下：

```text
表格预览：商品清单（#orders）
表头：商品 | 分类 | 说明 | 编号
示例行 1：青瓷茶杯 | 厨房用品 | 釉面细腻，适合日常使用。 | CN-001
示例行 2：手工织巾 | 家纺 | 清洗前请先 "单独" 浸泡。 | CN-002
按 Enter 确认导出，输入 n 取消：正在采集第 1/10 页：http://127.0.0.1:39283/page-1.html（2 行）
正在采集第 2/10 页：http://127.0.0.1:39283/page-2.html（2 行）
正在采集第 3/10 页：http://127.0.0.1:39283/page-3.html（3 行）
采集完成：共 3 页、7 行。
CSV 文件：/tmp/table-export-round3-cli/orders.csv
采集说明：/tmp/table-export-round3-cli/orders.summary.md
停止原因：下一页按钮不可用，已到末页
```

实际生成的完整 CSV（含多行单元格及逐行来源网址）为：

```csv
商品,分类,说明,编号,来源页
青瓷茶杯,厨房用品,釉面细腻，适合日常使用。,CN-001,http://127.0.0.1:39283/page-1.html
手工织巾,家纺,"清洗前请先 ""单独"" 浸泡。",CN-002,http://127.0.0.1:39283/page-1.html
春日花瓶,家居,"瓶口较窄，适合放置
单枝花。",CN-003,http://127.0.0.1:39283/page-2.html
限定礼盒,"礼品, 节庆","包装上印有 ""春日限定"" 字样。",CN-004,http://127.0.0.1:39283/page-2.html
蓝釉餐盘,厨房用品,蓝白渐变，适合摆放甜点。,CN-005,http://127.0.0.1:39283/page-3.html
旅行茶具,户外,"收纳后仅 12 厘米，附赠 ""便携袋""。",CN-006,http://127.0.0.1:39283/page-3.html
手写卡片,,留空分类，供导出时检查空单元格。,CN-007,http://127.0.0.1:39283/page-3.html
```

实际生成的采集说明记载了总页数、总行数、全部来源网址与停止原因：

```markdown
# 表格采集说明

实际采集页数：3
采集行数：7
CSV 文件：orders.csv
停止原因：下一页按钮不可用，已到末页

## 来源网址
1. `http://127.0.0.1:39283/page-1.html`（2 行）
2. `http://127.0.0.1:39283/page-2.html`（2 行）
3. `http://127.0.0.1:39283/page-3.html`（3 行）
```

## 本轮实际检查

真实 Playwright 烟测和现有 Ruff 检查均通过。烟测通过已安装 CLI 启动真实 Chromium，覆盖三页采集、单页上限、末页禁用按钮、重复页防护、异步加载、提交按钮拦截及 CSV 特殊字符；终端结果为“表格导出烟测通过”。Ruff 首次检查指出 `tests/test_table_export.py` 中一个未使用的 `pytest` 导入和导入顺序问题；移除无用导入并整理顺序后，同一命令再次通过，输出 `All checks passed!`。

```sh
uv run --offline python scripts/smoke_table_export.py
uv run --offline --extra dev ruff check \
  browser_pilot/table_export browser_pilot/table_export_reports \
  scripts/smoke_table_export.py tests/test_table_export.py \
  tests/test_table_extraction.py
```

暂存后运行的检查结果：`git diff --cached --check` 退出码为 `0`、无输出；`gitleaks protect --staged --redact --no-banner` 退出码为 `0`，扫描 1 个提交并报告 `no leaks found`。验证使用仓库内本地示例数据，提交不包含配置目录、Cookie、会话状态或生成的 CSV。

## 2026-12-16 本轮复审修复验证

修复真实 Chromium 烟测脚本的 `try` / `except` 缩进后，两个入口均可运行。完整 CI 工作流命令体按 `.github/workflows/ci.yml` 执行，安装步骤因本环境无法访问 PyPI 而设置 `UV_OFFLINE=true`，使用已缓存依赖与 Chromium；工作流中的 smoke、`pytest`、提取、表格导出、表单、网页监控和下载检查全部通过。全量测试结果为 `72 passed in 450.50s`，最后的下载选择测试为 `3 passed in 0.96s`。

```sh
UV_PROJECT_ENVIRONMENT="${TMPDIR:-/tmp}/venv" \
UV_CACHE_DIR="${TMPDIR:-/tmp}/uv-cache" \
PLAYWRIGHT_BROWSERS_PATH="${TMPDIR:-/tmp}/ms-playwright" \
UV_OFFLINE=true uv sync --extra dev
UV_OFFLINE=true uv run playwright install --with-deps chromium
UV_PROJECT_ENVIRONMENT="${TMPDIR:-/tmp}/venv" \
UV_CACHE_DIR="${TMPDIR:-/tmp}/uv-cache" \
PLAYWRIGHT_BROWSERS_PATH="${TMPDIR:-/tmp}/ms-playwright" \
UV_OFFLINE=true uv run python scripts/smoke_table_csv_export.py
```

`.github/workflows/ci.yml` 中的新烟测命令 `uv run python scripts/smoke_table_export.py` 也在上述完整工作流中通过。两个入口均由真实 Chromium 覆盖当前页多表选择、无表格时的中文安全提示和页面保持、UTF-8 CSV 特殊字符、完整三页与单页上限、末页禁用和重复页保护、异步表格更新，以及拒绝提交按钮。当前页 CDP 场景验证只导出选中表格的当前已加载数据，导出前后页面 URL、DOM 和内容不变；未选表格及未加载的下一页记录均未进入 CSV。

本轮 `python -m py_compile scripts/smoke_table_export.py scripts/smoke_table_csv_export.py` 与 `git diff --check` 通过。暂存区秘密扫描已完成：`gitleaks protect --staged --redact --no-banner` 报告 `no leaks found`；本记录仅包含本地示例和测试结果，不含浏览器配置、Cookie、会话状态或导出产物。

## 2026-12-16 开工基线、差异与发布门禁

开工前工作区干净，分支为 `ai/auto-20261222-browser-table-csv-export`，基线 `HEAD` / 远端分支均为 `fe044a3fb135ee133d00f023e7a881b7070fe694`。此前记录的完整工作流结果为 `72 passed in 450.50s`、下载选择测试为 `3 passed in 0.96s`；但原记录没有 CI 运行链接或 `head_sha`，因此不能据此声称该结果已与基线提交或外部工单绑定。该结果作为已知 CI 成功记录保留，不因 GitHub CLI 未登录而要求重跑。

| 门禁 | 开工前可核实材料 | 状态 |
| --- | --- | --- |
| P0 工单 | 工作区和本轮提供的材料均未包含工单编号、审批人、最终 `head_sha`、绑定该 SHA 的完整 CI 结果或批准记录。GitHub CLI 未登录，无法核查受限工单。 | 未核实 |
| WorkBuddy 工单 | 工作区和本轮提供的材料均未包含工单编号、审批人、最终 `head_sha`、绑定该 SHA 的完整 CI 结果或批准记录；环境中无可用 WorkBuddy CLI。 | 未核实 |
| 双单放行 | 没有可验证的 P0 与 WorkBuddy 双单明确批准记录，故无法记录正向放行。 | **不放行（NO-GO）** |

本轮未编造工单编号、审批人、CI 运行链接、最终 `head_sha` 或授权。明确的发布决定为 **NO-GO**，不是待默认为通过的状态。工单负责人须补充两单编号、同一最终 `head_sha` 的完整全绿结果和明确审批记录，才能重新评估。代码提交和推送不代表发布获批。

开工前基线的已知 CI 成功结果不因 GitHub CLI 未登录而重跑；该历史结果没有可核验的运行 URL / run ID，也没有证据表明 P0 与 WorkBuddy 单据已通过。开工前 `head_sha` 为 `fe044a3fb135ee133d00f023e7a881b7070fe694`；它不能替代最终代码提交的 `head_sha`。

下列证据文件保存 `a89719f`、`fe044a3` 的提交元数据和完整差异，而不只是统计摘要；内容由对应不可变 Git 对象生成：

- `docs/validation/artifacts/table-export-round3/a89719f-完整差异.patch`：完整提交 `a89719fef0f75ae87857081582f25df4d5596547` 差异，219 行，SHA-256 `d817fe6a51b7edd2e8de3befb719c3dce0135cc74b6e434a9c35c0bf2e4c4a22`。
- `docs/validation/artifacts/table-export-round3/fe044a3-完整差异.patch`：完整提交 `fe044a3fb135ee133d00f023e7a881b7070fe694` 差异，82 行，SHA-256 `980978abf59b3a26a29a3e707c61f04f85cf363e72183b6c9d92348d8186c8a2`。

可用以下命令重新生成并逐字核验完整补丁：

```sh
git show --format=fuller --find-renames --no-ext-diff a89719fef0f75ae87857081582f25df4d5596547 > docs/validation/artifacts/table-export-round3/a89719f-完整差异.patch
git show --format=fuller --find-renames --no-ext-diff fe044a3fb135ee133d00f023e7a881b7070fe694 > docs/validation/artifacts/table-export-round3/fe044a3-完整差异.patch
cmp docs/validation/artifacts/table-export-round3/a89719f-完整差异.patch <(git show --format=fuller --find-renames --no-ext-diff a89719fef0f75ae87857081582f25df4d5596547)
cmp docs/validation/artifacts/table-export-round3/fe044a3-完整差异.patch <(git show --format=fuller --find-renames --no-ext-diff fe044a3fb135ee133d00f023e7a881b7070fe694)
```

### 本轮完整本地工作流结果

按 `.github/workflows/ci.yml` 顺序执行完整命令体；使用本地缓存依赖和 Chromium（`UV_OFFLINE=true`），未触发新的 GitHub Actions 运行。整套命令退出码为 `0`，安装、浏览器安装、全部 smoke、提取及产物检查、全量测试、下载选择测试和下载收集均通过：`pytest -q` 为 `72 passed in 227.57s`，`tests/test_download_selection.py -q` 为 `3 passed in 0.54s`。此为本地工作流结果，不伪称为 GitHub Actions 链接或 P0 / WorkBuddy 工单审批；该运行发生在最终提交创建前，因此不能冒充绑定最终 `head_sha` 的外部 CI 记录。

执行命令及完整步骤清单以仓库 `.github/workflows/ci.yml` 为准：`uv sync --extra dev`、`uv run playwright install --with-deps chromium`、全部 recipes/browser smoke、`uv run pytest -q`、网页提取与恢复、表格导出、表单、页面监控、下载 smoke、下载选择测试及下载收集。工作流内所有步骤均退出成功，未跳过失败步骤或仅以定向测试代替完整工作流。

## 2026-12-16 脱敏真实入口烟测证据

将页面夹具中的收件人和地址字段改为明确的合成测试数据。通过真实 Chromium 打开本地夹具，并由已安装的 `browser-pilot table-export --cdp-url` 产品入口交互选择第 2 张表、检查预览、确认导出；脚本使用 UTF-8 `csv.DictReader` 逐字段读取并验证 CSV。截图由同一 Chromium 页面生成，收件人与地址列在截图时覆盖为“已脱敏”，随后移除遮罩并再次验证 DOM 还原。

下列目录保存本轮验证产物，不含 Chromium profile、Cookie 或会话状态：

- `docs/validation/artifacts/table-export-round3/当前页选择与预览.txt`：产品 CLI 的选择及预览输出，动态本地端口已规范化。
- `docs/validation/artifacts/table-export-round3/当前页.csv`：产品入口实际导出的 UTF-8 CSV。
- `docs/validation/artifacts/table-export-round3/当前页-脱敏.png`：真实 Chromium 页面截图，收件人和地址字段已遮罩。
- `docs/validation/artifacts/table-export-round3/烟测核对.json`：选择、预览顺序、CSV 表头和行数、当前页范围、脱敏字段以及前三项产物的 SHA-256。

可在仓库根目录将真实产品入口烟测及证据重新生成到一个全新目录：

```sh
evidence_dir="$(mktemp -d)/table-export-round3"
uv run --offline python scripts/smoke_table_export.py --evidence-dir "$evidence_dir"
```

本轮命令由真实 Chromium 完成第 2 张表选择、预览后确认、UTF-8 CSV 逐字段读取核对及脱敏截图。已提交证据的 SHA-256 记录在 `烟测核对.json`，可用 `sha256sum` 重新计算并逐项比对；截图和 CSV 均为合成数据。完整工作流成功不等同于 P0 / WorkBuddy 审批，也不改变当前 **NO-GO** 发布决定。
