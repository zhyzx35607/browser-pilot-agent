本目录由 scripts/smoke_paginated_table_csv.py 生成，供独立审查。
commands/ 保存正式 CLI 的命令行和 stdin；stdout/ 与 stderr/ 保存逐次输出；
csv/ 保存 CLI 原样生成的 CSV 与采集摘要；screenshots/ 保存真实 Chromium 翻页截图；
CLI 每次运行都使用隔离的临时 Chromium 用户目录，并在命令结束后删除。
