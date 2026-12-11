# 网页截图比较第二轮验收记录

验收日期为 2026-12-10，代码基准为 `0085b8c`。

## 本地网页浏览器烟测

从仓库根目录运行以下命令，退出码为 `0`。

```sh
uv run python scripts/smoke_screenshot_compare.py
```

烟测通过本地 HTTP 服务提供同一网页的前后版本，并使用真实 Chromium 经截图比较 CLI 捕获页面。页面标题、版本文字和面板颜色发生变化，前后截图均为 `1280×800`。结果报告检测到 `151,783 / 1,024,000` 个变化像素，占 `14.82%`。脚本检查改动面板中的采样点在差异图中显示为红色，并在 Chromium 中打开差异图核对其可见性。命令输出为“本地网页截图比较烟测通过”。

截图、差异图、并排图和 HTML 报告位于被 Git 忽略的 `results/screenshot-compare-smoke/`。

## 完整测试套件

运行以下命令，退出码为 `0`。

```sh
uv run --extra dev pytest -q
```

结果为 `38 passed in 82.03s`。

## 密钥与脱敏扫描

运行 `gitleaks detect --source . --redact --no-banner`，退出码为 `0`。扫描覆盖 21 个提交，结果为 `no leaks found`。

## 本轮复验（2026-12-11）

Chromium 已通过 `uv run playwright install chromium` 安装。针对截图比较的回归测试运行 `uv run --extra dev pytest -q tests/test_screenshot_compare.py`，结果为 `3 passed in 32.90s`。尺寸包围框用例使用相同高度、不同宽度的输入，以单独验证新增列与像素变化共同形成的紧致范围。

真实 Playwright 烟测运行 `uv run python scripts/smoke_screenshot_compare.py --out /tmp/browser-pilot-screenshot-compare-round2-smoke`，退出码为 `0`。烟测由本地 HTTP 页面生成两张 `1280×800` 截图，检测到 `151,783 / 1,024,000` 个变化像素；Chromium 成功打开差异图，并在比较报告及截图画廊中验证文件选择、差异预览和 PNG 下载。两处下载文件均为可解码的 `1280×800` PNG，差异区域采样像素为红色。

本轮运行 `gitleaks detect --source . --redact --no-banner`，扫描 61 个提交，未发现密钥。
