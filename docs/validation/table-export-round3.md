# 分页表格第三轮验收记录

本轮在当前工作区重新验证 `table-export` 命令行入口和真实 Chromium 分页采集，并记录可在仓库根目录复现的命令。历史验证日期为 2026-12-08；本次补交证据执行于 2026-12-19。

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

## 评审补交：表格选择与 CSV 产物烟测

以下是本轮针对提交 `e190c7d` 实际执行的独立烟测。执行目录为仓库根目录；使用已缓存的 Chromium 和 uv 依赖，`UV_OFFLINE=1` 明确禁止联网下载。标准输出和错误输出分别原样保存，退出码由同一 shell 捕获：

```sh
set +e
UV_OFFLINE=1 \
UV_PROJECT_ENVIRONMENT=/data/factory-tmp/auto-20280207-browser-table-csv-export/venv \
UV_CACHE_DIR=/data/goal-cache/uv \
PLAYWRIGHT_BROWSERS_PATH=/root/.cache/ms-playwright \
uv run python scripts/smoke_table_csv_export.py \
  > /tmp/table-csv-smoke.stdout.log \
  2> /tmp/table-csv-smoke.stderr.log
smoke_status=$?
cat /tmp/table-csv-smoke.stdout.log
cat /tmp/table-csv-smoke.stderr.log >&2
printf 'SMOKE_EXIT_CODE=%s\n' "$smoke_status"
exit "$smoke_status"
```

`SMOKE_EXIT_CODE=0`。以下代码块分别是 `/tmp/table-csv-smoke.stdout.log` 和 `/tmp/table-csv-smoke.stderr.log` 的完整内容；没有省略或折叠任何烟测输出。

### 完整标准输出

```text
$ printf '2\n\n' | /data/factory-tmp/auto-20280207-browser-table-csv-export/venv/bin/browser-pilot table-export --cdp-url http://127.0.0.1:40033 --out /data/factory-tmp/auto-20280207-browser-table-csv-export/browser-pilot-table-csv-r0b1de52/selected-second-table.csv
退出码：0
CLI 标准输出：
当前页面：http://127.0.0.1:36789/tables.html
可见表格：
  1. 仓库概览（禁止导出）；1 行、2 列；表头：仓库 | 库存
  2. 订单明细（含合并单元格）；2 行、3 列；表头：订单号 | 商品信息 | 商品 | 备注
输入表格序号选择，输入 q 取消：
表格预览：订单明细（含合并单元格）（#orders）
表头：订单号 | 商品信息 / 商品 | 商品信息 / 备注
示例行 1：ORD-2026-001 | 桂花乌龙茶 | 礼盒含逗号, 并有 "引号"。
示例行 2：ORD-2026-001 | 青梅蜜饯 | 第一行
第二行，包装内附手写卡片。
按 Enter 确认导出，输入 n 取消：采集完成：共 1 页、2 行。
来源网址：http://127.0.0.1:36789/tables.html
CSV 文件：/data/factory-tmp/auto-20280207-browser-table-csv-export/browser-pilot-table-csv-r0b1de52/selected-second-table.csv
采集说明：/data/factory-tmp/auto-20280207-browser-table-csv-export/browser-pilot-table-csv-r0b1de52/selected-second-table.summary.md
停止原因：只导出当前页面已加载的数据，未触发分页
生成文件证据：
  /data/factory-tmp/auto-20280207-browser-table-csv-export/browser-pilot-table-csv-r0b1de52/selected-second-table.csv (281 bytes, sha256=ded55e2ab90f29717b97b0577ce56987f377eaba0e5dcc26424bbe71cfb637e4)
订单号,商品信息 / 商品,商品信息 / 备注,来源页
ORD-2026-001,桂花乌龙茶,"礼盒含逗号, 并有 ""引号""。",http://127.0.0.1:36789/tables.html
ORD-2026-001,青梅蜜饯,"第一行
第二行，包装内附手写卡片。",http://127.0.0.1:36789/tables.html
  /data/factory-tmp/auto-20280207-browser-table-csv-export/browser-pilot-table-csv-r0b1de52/selected-second-table.summary.md (242 bytes, sha256=bfb00aa95ab48fc40387e7a92e4bbe1df78f3ee2e8ecb9723575e7ed8d542612)
# 表格采集说明

实际采集页数：1
采集行数：2
CSV 文件：selected-second-table.csv
停止原因：只导出当前页面已加载的数据，未触发分页

## 来源网址
1. `http://127.0.0.1:36789/tables.html`（2 行）

$ /data/factory-tmp/auto-20280207-browser-table-csv-export/venv/bin/browser-pilot table-export --cdp-url http://127.0.0.1:40033 --out /data/factory-tmp/auto-20280207-browser-table-csv-export/browser-pilot-table-csv-r0b1de52/no-table.csv
退出码：2
生成文件证据：CSV 与 summary 均不存在（/data/factory-tmp/auto-20280207-browser-table-csv-export/browser-pilot-table-csv-r0b1de52/no-table.csv, /data/factory-tmp/auto-20280207-browser-table-csv-export/browser-pilot-table-csv-r0b1de52/no-table.summary.md）

$ /data/factory-tmp/auto-20280207-browser-table-csv-export/venv/bin/browser-pilot table-export --cdp-url http://127.0.0.1:40033 --out /data/factory-tmp/auto-20280207-browser-table-csv-export/browser-pilot-table-csv-r0b1de52/out-of-range.csv --table-index 3
退出码：2
CLI 标准输出：
当前页面：http://127.0.0.1:36789/tables.html
可见表格：
  1. 仓库概览（禁止导出）；1 行、2 列；表头：仓库 | 库存
  2. 订单明细（含合并单元格）；2 行、3 列；表头：订单号 | 商品信息 | 商品 | 备注
生成文件证据：CSV 与 summary 均不存在（/data/factory-tmp/auto-20280207-browser-table-csv-export/browser-pilot-table-csv-r0b1de52/out-of-range.csv, /data/factory-tmp/auto-20280207-browser-table-csv-export/browser-pilot-table-csv-r0b1de52/out-of-range.summary.md）
表格 CSV 烟测通过：交互选择第二张表、逐单元格 CSV 核对、无表与编号越界失败均符合预期。
```

### 完整错误输出

```text
CLI 标准错误：
browser-pilot 错误：当前 Chromium 页面没有可见的 HTML 表格
CLI 标准错误：
browser-pilot 错误：表格序号无效：请输入上方可见表格列表中的有效编号（1 到 2）
```

### 生成文件与覆盖范围

成功场景生成的 CSV 和汇总文件分别为：

```csv
订单号,商品信息 / 商品,商品信息 / 备注,来源页
ORD-2026-001,桂花乌龙茶,"礼盒含逗号, 并有 ""引号""。",http://127.0.0.1:36789/tables.html
ORD-2026-001,青梅蜜饯,"第一行
第二行，包装内附手写卡片。",http://127.0.0.1:36789/tables.html
```

CSV 路径为 `/data/factory-tmp/auto-20280207-browser-table-csv-export/browser-pilot-table-csv-r0b1de52/selected-second-table.csv`，大小 `281` 字节，SHA-256 为 `ded55e2ab90f29717b97b0577ce56987f377eaba0e5dcc26424bbe71cfb637e4`。对应的完整 `.summary.md` 为：

```markdown
# 表格采集说明

实际采集页数：1
采集行数：2
CSV 文件：selected-second-table.csv
停止原因：只导出当前页面已加载的数据，未触发分页

## 来源网址
1. `http://127.0.0.1:36789/tables.html`（2 行）
```

汇总文件路径为 `/data/factory-tmp/auto-20280207-browser-table-csv-export/browser-pilot-table-csv-r0b1de52/selected-second-table.summary.md`，大小 `242` 字节，SHA-256 为 `bfb00aa95ab48fc40387e7a92e4bbe1df78f3ee2e8ecb9723575e7ed8d542612`。

证据覆盖关系如下：

- **列表**：CLI 先列出两张可见表格及其行列数和表头，分别为 `1` 号仓库概览和 `2` 号订单明细。
- **按编号导出**：输入 `2` 后只预览并导出 `#orders`；CSV 中没有第一张表的标记文本，且逐单元格读取结果与预期完全一致。
- **中文与特殊字符**：CSV 保留中文、逗号、双引号及单元格内换行；逗号字段使用引号包裹，双引号按 RFC 4180 规则成对转义。
- **合并单元格**：第二张表标题明确标注“含合并单元格”，`rowspan` 的订单号在两行展开，`colspan` 的多级表头展开为 `商品信息 / 商品` 和 `商品信息 / 备注`。
- **无表格**：CLI 返回 `2`，标准错误为“当前 Chromium 页面没有可见的 HTML 表格”，`no-table.csv` 和 `no-table.summary.md` 均不存在。
- **无效编号**：`--table-index 3` 在仅有 2 张表时返回 `2`，标准错误为“表格序号无效……（1 到 2）”，`out-of-range.csv` 和 `out-of-range.summary.md` 均不存在；两种失败都没有伪成功文件。

## 补交：专项测试与代码检查

表格导出和表格提取联测的实际命令及完整输出为：

```sh
UV_OFFLINE=1 \
UV_PROJECT_ENVIRONMENT=/data/factory-tmp/auto-20280207-browser-table-csv-export/venv \
UV_CACHE_DIR=/data/goal-cache/uv \
PLAYWRIGHT_BROWSERS_PATH=/root/.cache/ms-playwright \
uv run --offline --extra dev pytest -q \
  --basetemp /tmp/browser-pilot-table-export-round3-pytest-rerun \
  tests/test_table_export.py tests/test_table_extraction.py
```

```text
..........                                                               [100%]
10 passed in 32.99s
```

专项 Ruff 命令及输出：

```sh
UV_OFFLINE=1 \
UV_PROJECT_ENVIRONMENT=/data/factory-tmp/auto-20280207-browser-table-csv-export/venv \
UV_CACHE_DIR=/data/goal-cache/uv \
PLAYWRIGHT_BROWSERS_PATH=/root/.cache/ms-playwright \
uv run --offline --extra dev ruff check \
  browser_pilot/table_export scripts/smoke_table_csv_export.py tests/test_table_export.py
```

```text
All checks passed!
```

## 补交：CI 工作流完整重放

本地以 `.github/workflows/ci.yml` 的 `run` 内容为准，按原顺序逐条执行；不是删减后的“相似命令”或远程状态推测。安装步骤和测试步骤的完整命令如下：

```sh
sudo apt-get update
sudo apt-get install --no-install-recommends -y poppler-utils xdotool xvfb

export UV_PROJECT_ENVIRONMENT="${TMPDIR:-/tmp}/venv"
export UV_CACHE_DIR="${TMPDIR:-/tmp}/uv-cache"
export PLAYWRIGHT_BROWSERS_PATH="${TMPDIR:-/tmp}/ms-playwright"
uv sync --extra dev
uv run playwright install --with-deps chromium
uv run python scripts/smoke_action_recorder.py
uv run python scripts/smoke_recipe_replay.py
uv run python scripts/smoke_page_change_report.py
uv run python scripts/smoke_recipe_form_fill.py
uv run python scripts/smoke_form_fill_template.py
uv run python scripts/smoke_recipe_upload_delivery.py
uv run python scripts/smoke_recipe_failure_scene.py
xvfb-run -a uv run python scripts/smoke_saved_sessions.py
uv run python scripts/smoke_responsive_previews.py
uv run python scripts/smoke_responsive_screenshots.py
uv run python scripts/smoke_screenshot_gallery.py
uv run python scripts/smoke_page_capture_gallery.py
uv run python scripts/smoke_visual_compare.py
uv run python scripts/smoke_page_visual_compare.py
uv run python scripts/smoke_screenshot_compare.py
uv run python scripts/smoke_page_capture.py
uv run python scripts/smoke_page_screenshots.py
uv run python scripts/smoke_page_pdf.py
uv run python scripts/smoke_page_snapshot.py
uv run python scripts/smoke_accessibility_report.py
uv run python scripts/smoke_annotated_capture.py
uv run python scripts/smoke_form_json_export.py
uv run pytest -q
uv run python scripts/smoke_session_bookmarks.py
uv run python scripts/smoke_page_compare.py --launch
uv run browser-pilot extract examples/table_recipe.yaml --out "${TMPDIR:-/tmp}/products.csv"
test -s "${TMPDIR:-/tmp}/products.csv"
test -s "${TMPDIR:-/tmp}/products.png"
bash scripts/smoke_extract_recovery.sh
uv run python scripts/smoke_extract_ci_recovery.py
uv run python scripts/smoke_table_export.py
uv run python scripts/smoke_page_table_csv_export.py
uv run python scripts/smoke_table_csv_export.py
uv run python scripts/smoke-form-fill.py
uv run python scripts/smoke-page-watch.py
uv run python scripts/smoke-linked-downloads.py
uv run python scripts/smoke_download_results.py
uv run python -m pytest tests/test_download_selection.py -q
uv run python scripts/smoke-download-collector.py
uv run python scripts/smoke_url_audit.py
```

重放结果：`CI_EXIT_CODE=0`；完整标准输出保存于 `/data/factory-tmp/auto-20280207-browser-table-csv-export/browser-pilot-ci-round4-1797656576/stdout.log`，完整错误输出保存于 `/data/factory-tmp/auto-20280207-browser-table-csv-export/browser-pilot-ci-round4-1797656576/stderr.log`。两份日志的 SHA-256 分别为 `d9743c6a8d08dc85d84c5b82a1090b1a6f79fdc6b8a8250b55e1e865071a3251` 和 `9881cfe1013a186a08d186a085fbc7fcd9894d4716a1ee5355d380d62c96a4c6`；完整 pytest 行为 `150 passed in 305.36s (0:05:05)`。日志还明确记录新增烟测的通过行“表格 CSV 烟测通过：交互选择第二张表、逐单元格 CSV 核对、无表与编号越界失败均符合预期。”，以及失败场景的两个预期退出码 `2`，因此既有检查未被删除或削弱。

## 补交：测试与 CI 的完整差异

以下是相对 `e190c7d^..e190c7d` 的完整差异输出，仅涉及 `tests/test_table_export.py` 和 `.github/workflows/ci.yml`；没有隐藏的删减：

为避免文档自身出现不可见的行尾空白，统一差异中的空白上下文行以可见符号 `␠` 表示；其余内容按原始 unified diff 保留。

```diff
diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml
index db021c1..a092233 100644
--- a/.github/workflows/ci.yml
+++ b/.github/workflows/ci.yml
@@ -58,6 +58,7 @@ jobs:
           uv run python scripts/smoke_extract_ci_recovery.py
           uv run python scripts/smoke_table_export.py
           uv run python scripts/smoke_page_table_csv_export.py
+          uv run python scripts/smoke_table_csv_export.py
           uv run python scripts/smoke-form-fill.py
           uv run python scripts/smoke-page-watch.py
           uv run python scripts/smoke-linked-downloads.py
diff --git a/tests/test_table_export.py b/tests/test_table_export.py
index dc8f547..287c414 100644
--- a/tests/test_table_export.py
+++ b/tests/test_table_export.py
@@ -1,7 +1,12 @@
 from playwright.sync_api import sync_playwright
␠
 from browser_pilot.cli import build_parser
-from browser_pilot.table_export.extractor import extract_table
+from browser_pilot.table_export import command as table_export_command
+from browser_pilot.table_export.discovery import list_visible_tables
+from browser_pilot.table_export.extractor import (
+    _validate_next_page_control,
+    extract_table,
+)
␠
␠
 def test_table_export_arguments_cover_url_selectors_and_page_limit() -> None:
@@ -130,3 +135,121 @@ def test_table_export_makes_colliding_duplicate_headers_unique() -> None:
     assert headers == ["名称", "名称 (2)", "名称 (2) (2)"]
     assert len(headers) == len(set(headers))
     assert rows == [{headers[0]: "甲", headers[1]: "乙", headers[2]: "丙"}]
+
+
+def test_table_export_expands_rowspan_and_colspan_and_reports_column_count() -> None:
+    with sync_playwright() as playwright:
+        browser = playwright.chromium.launch(headless=True)
+        try:
+            page = browser.new_page()
+            page.set_content(
+                """<!doctype html><meta charset="utf-8">
+                <table id="inventory">
+                  <thead>
+                    <tr><th rowspan="2">仓库</th><th colspan="2">商品库存</th>
+                      <th rowspan="2">备注</th></tr>
+                    <tr><th>商品</th><th>数量</th></tr>
+                  </thead>
+                  <tbody>
+                    <tr><td rowspan="2">北仓</td><td>青瓷茶杯</td><td>12</td>
+                      <td>完整</td></tr>
+                    <tr><td colspan="2">亚麻毛巾（缺货）</td><td>待补货</td></tr>
+                  </tbody>
+                </table>"""
+            )
+
+            tables = list_visible_tables(page)
+            rows, summary = extract_table(page, "#inventory")
+        finally:
+            browser.close()
+
+    assert summary["headers"] == [
+        "仓库",
+        "商品库存 / 商品",
+        "商品库存 / 数量",
+        "备注",
+    ]
+    assert rows == [
+        {
+            "仓库": "北仓",
+            "商品库存 / 商品": "青瓷茶杯",
+            "商品库存 / 数量": "12",
+            "备注": "完整",
+        },
+        {
+            "仓库": "北仓",
+            "商品库存 / 商品": "亚麻毛巾（缺货）",
+            "商品库存 / 数量": "亚麻毛巾（缺货）",
+            "备注": "待补货",
+        },
+    ]
+    assert tables[0]["column_count"] == 4
+
+
+def test_table_export_table_menu_shows_dimensions_and_rejects_out_of_range_index(
+    monkeypatch, capsys
+) -> None:
+    class Page:
+        url = "https://example.test/orders"
+
+    monkeypatch.setattr(
+        table_export_command,
+        "list_visible_tables",
+        lambda page: [
+            {
+                "caption": "订单",
+                "headers": ["编号", "金额"],
+                "rows": 3,
+                "column_count": 2,
+                "selector": "#orders",
+            }
+        ],
+    )
+
+    for index in (0, 2):
+        try:
+            table_export_command._choose_visible_table(Page(), table_index=index)
+        except ValueError as exc:
+            assert str(exc) == (
+                "表格序号无效：请输入上方可见表格列表中的有效编号（1 到 1）"
+            )
+        else:
+            raise AssertionError("invalid table index should be rejected")
+
+    output = capsys.readouterr().out
+    assert "3 行、2 列" in output
+    assert "表头：编号 | 金额" in output
+
+
+def test_table_export_does_not_read_password_value_when_rejecting_form_control() -> None:
+    with sync_playwright() as playwright:
+        browser = playwright.chromium.launch(headless=True)
+        try:
+            page = browser.new_page()
+            page.set_content(
+                '<input id="password" type="password" value="不可读取的凭据">'
+            )
+            page.evaluate(
+                """() => {
+                  const input = document.querySelector('#password');
+                  Object.defineProperty(input, 'value', {
+                    get() {
+                      window.passwordValueReads = (window.passwordValueReads || 0) + 1;
+                      return '不可读取的凭据';
+                    }
+                  });
+                }"""
+            )
+
+            try:
+                _validate_next_page_control(page.locator("#password"), "#password")
+            except ValueError as exc:
+                assert "表单提交控件，已拒绝点击" in str(exc)
+            else:
+                raise AssertionError("password inputs should not be accepted as pagination")
+
+            value_reads = page.evaluate("window.passwordValueReads || 0")
+        finally:
+            browser.close()
+
+    assert value_reads == 0
```

差异显示 CI 仅新增 `uv run python scripts/smoke_table_csv_export.py` 一条命令；测试仅新增合并单元格展开、表格列表维度/越界编号和密码控件拒绝三类高信号回归，未删除或放宽任何既有测试、烟测或工作流步骤。
