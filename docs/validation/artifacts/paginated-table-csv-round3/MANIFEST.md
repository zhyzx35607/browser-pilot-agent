# 分页表格 CSV 烟测产物

每个场景在 commands/ 中记录正式 CLI 命令和 stdin；stdout/ 与 stderr/ 保存完整输出。
csv/ 中的文件由 CLI 直接生成；未更新场景保留了非零退出时的一行部分结果。
screenshots/ 中的 PNG 来自真实 Chromium 加载并翻页后的页面。
每个 CLI 场景使用独立的 Chromium 配置目录；命令结束后立即删除目录内容。

## 文件

- `README.txt`
- `REVIEW.md`
- `commands/complete-three-pages.txt`
- `commands/current-page.txt`
- `commands/last-page.txt`
- `commands/legacy-single-page.txt`
- `commands/missing-table-selector.txt`
- `commands/repeated-row-across-pages.txt`
- `commands/two-page-limit.txt`
- `commands/unchanged-page.txt`
- `csv/complete-three-pages.csv`
- `csv/complete-three-pages.summary.md`
- `csv/current-page.csv`
- `csv/current-page.summary.md`
- `csv/last-page.csv`
- `csv/last-page.summary.md`
- `csv/legacy-single-page.csv`
- `csv/legacy-single-page.summary.md`
- `csv/repeated-row-across-pages.csv`
- `csv/repeated-row-across-pages.summary.md`
- `csv/two-page-limit.csv`
- `csv/two-page-limit.summary.md`
- `csv/unchanged-page.csv`
- `csv/unchanged-page.summary.md`
- `formal-command.log`
- `screenshots/duplicate-page-1.png`
- `screenshots/duplicate-page-2.png`
- `screenshots/page-1.png`
- `screenshots/page-2.png`
- `screenshots/page-3.png`
- `screenshots/stalled-page.png`
- `stderr/complete-three-pages.txt`
- `stderr/current-page.txt`
- `stderr/last-page.txt`
- `stderr/legacy-single-page.txt`
- `stderr/missing-table-selector.txt`
- `stderr/repeated-row-across-pages.txt`
- `stderr/two-page-limit.txt`
- `stderr/unchanged-page.txt`
- `stdout/complete-three-pages.txt`
- `stdout/current-page.txt`
- `stdout/last-page.txt`
- `stdout/legacy-single-page.txt`
- `stdout/missing-table-selector.txt`
- `stdout/repeated-row-across-pages.txt`
- `stdout/two-page-limit.txt`
- `stdout/unchanged-page.txt`
- `target-5bf0502.patch`

profiles/ 不保留 Chromium 配置文件。
