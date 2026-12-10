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
