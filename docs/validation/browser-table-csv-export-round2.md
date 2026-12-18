# 网页表格 CSV 导出第二轮补充验收

验证日期：2026-12-18。目标提交：`40444026bc2fa36ec28d5f2c3aff4bfe36f87cce`（短号 `4044402`）。本记录补齐完整补丁、可复跑的实际烟测证据、CI 工作流本地重放结果，以及提交前的能力审计。

## 完整补丁

完整可审阅补丁归档在 [`browser-table-csv-export-4044402.patch`](browser-table-csv-export-4044402.patch)。该文件由 `git show --format=fuller --binary 4044402` 生成，包含提交元数据和提交中的全部 7 个文件改动（622 行新增、65 行删除），不是摘要或节选。

## 新增烟测实跑

以下命令在仓库根目录实际执行；日志写入 `/tmp/page-table-csv-smoke-round2.log`，终端完整打印日志和最终退出码。烟测命令退出码为 `0`。

```sh
set +e
UV_PROJECT_ENVIRONMENT="${TMPDIR:-/tmp}/venv" \
UV_CACHE_DIR="${TMPDIR:-/tmp}/uv-cache" \
PLAYWRIGHT_BROWSERS_PATH="${TMPDIR:-/tmp}/ms-playwright" \
uv run python scripts/smoke_page_table_csv_export.py \
  > /tmp/page-table-csv-smoke-round2.log 2>&1
smoke_status=$?
cat /tmp/page-table-csv-smoke-round2.log
printf '\nSMOKE_EXIT_CODE=%s\n' "$smoke_status"
exit "$smoke_status"
```

实际关键输出：

```text
可见表格：
  1. 仓库概览（固定表）；1 行；表头：仓库 | 库存
  2. 订单明细（动态表）；2 行；表头：订单号 | 商品 | 备注
表格预览：订单明细（动态表）（#dynamic-orders-table）
示例行 1：ORD-2026-001 | 桂花乌龙茶 | 礼盒含逗号, 和 "引号"。
示例行 2：ORD-2026-002 | 青梅蜜饯 | 第一行
第二行，包装内附手写卡片。
采集完成：共 1 页、2 行。
停止原因：只导出当前页面已加载的数据，未触发分页
browser-pilot 错误：当前 Chromium 页面没有可见的 HTML 表格
表格选择与 CSV 导出烟测通过：已验证两张表发现、编号选择、动态表导出、独立 CSV 读取，以及无表提示和不落盘。
SMOKE_EXIT_CODE=0
```

烟测先让 CLI 自动列出两张表，并通过 `--table-index 2` 选择动态订单表；之后实际读取 CLI 生成的 CSV，而非仅匹配终端文本。独立 `csv.DictReader` 校验表头、两条记录、来源网址、未混入固定表数据，并检查逗号、双引号和单元格换行的 CSV 转义；采集说明也核对页数、行数和来源。另一次选择器兼容路径同样导出并独立校验 CSV。

无表场景中，被测 CLI 返回码必须为 `2`，标准错误必须包含上面的中文提示；烟测同时断言没有 CSV 和 `.summary.md` 文件。该预期失败不会使烟测失败：整支烟测正常返回 `0`，日志中的最终通过行确认上述检查全部通过。

## CI 工作流本地重放

2026-12-18 按 [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml) 中的安装步骤和测试步骤，依原顺序执行全部命令。执行包括安装 `poppler-utils`、`xdotool`、`xvfb`，`uv sync --extra dev`，安装 Playwright Chromium，以及该工作流中的全部烟测、完整 pytest、命令行导出和产物断言。此次重放实际经过的检查为：

- 配方与浏览器交互：`smoke_action_recorder.py`、`smoke_recipe_replay.py`、`smoke_page_change_report.py`、`smoke_recipe_form_fill.py`、`smoke_form_fill_template.py`、`smoke_recipe_upload_delivery.py`、`smoke_recipe_failure_scene.py`、`smoke_saved_sessions.py`。
- 页面与视觉能力：`smoke_responsive_previews.py`、`smoke_screenshot_gallery.py`、`smoke_page_capture_gallery.py`、`smoke_visual_compare.py`、`smoke_page_visual_compare.py`、`smoke_screenshot_compare.py`、`smoke_page_capture.py`、`smoke_page_screenshots.py`、`smoke_page_pdf.py`、`smoke_page_snapshot.py`、`smoke_accessibility_report.py`、`smoke_annotated_capture.py`、`smoke_session_bookmarks.py`、`smoke_page_compare.py --launch`。
- 提取与 CSV：`uv run pytest -q`（实际结果 `135 passed in 248.44s`）、示例 `browser-pilot extract` 及 CSV/PNG 非空断言、`smoke_extract_recovery.sh`、`smoke_extract_ci_recovery.py`、`smoke_table_export.py`、本次新增的 `smoke_page_table_csv_export.py`。
- 表单、监视、下载和审计：`smoke-form-fill.py`、`smoke-page-watch.py`、`smoke-linked-downloads.py`、`smoke_download_results.py`、`tests/test_download_selection.py -q`（实际结果 `8 passed in 0.42s`）、`smoke-download-collector.py`、`smoke_url_audit.py`。

工作流命令块完成，实跑日志保存在 `/tmp/ci-workflow-round2.log`，日志末尾记录 `WORKFLOW_EXIT_CODE=0`，执行器也以退出码 `0` 结束。此次是 CI YAML 命令在本地完整重放通过，不是对远端 GitHub Actions 运行状态的声明；该进程正常完成，并非超时或失败。

## 脱敏与提交前检查

对源文件和验收记录（不含原样归档的完整补丁）执行 `git diff --cached --check -- . ':(exclude)docs/validation/browser-table-csv-export-4044402.patch'`，退出码为 `0`。补丁归档保留目标提交中的原始空白字节，因此从空白检查中排除，并以字节比对验证完整性。使用 `gitleaks detect --source . --no-git --redact --no-banner` 对当前工作树（含新增补充材料）执行密钥扫描，退出码为 `0`，输出为 `no leaks found`；该扫描检查工作树文件，不扫描 Git 历史。另以 `cmp -s <(git show --format=fuller --binary 4044402) docs/validation/browser-table-csv-export-4044402.patch` 比对归档，退出码为 `0`，确认归档与目标提交完全一致。

## 实施前能力与命令入口审计

对照 `4044402^`（实施前版本）检查：网页表格 CSV 导出本身并非本提交首次加入。旧版 `browser_pilot/cli.py` 已注册 `table-export` 和兼容别名 `tables`；旧版 `browser_pilot/table_export/command.py` 已支持 CSS 表格选择、CSV 输出、分页及 `--next-selector` / `--max-pages`。旧 URL 模式要求指定 `--table-selector`（兼容 `--selector`、`--table`）；CDP 模式则已能发现当前 Chromium 页面中的表格并交互选择。因此，不将“首次支持表格发现”或“首次支持导出 CSV”归功于 `4044402`。

本提交增加的是 URL 模式下可见表格自动发现、`--table-index` / `--index` 编号选择，以及对延迟渲染表格的等待和稳定性处理；烟测验证了自动发现编号选择，也回归了原选择器入口。命令入口仍是 `browser-pilot table-export`（`tables` 为既有兼容别名）。
