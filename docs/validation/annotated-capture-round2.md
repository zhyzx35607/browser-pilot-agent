# Annotated capture round 2 validation

Date: 2026-12-10

Command:

```sh
uv run python scripts/smoke_annotated_capture.py
```

Result: passed with exit code `0` using real Playwright Chromium. The command printed `网页截图、框选、箭头、文字和 PNG 保存冒烟验证通过。`

The smoke run opened the local example article, captured a full-page original PNG, and saved an annotated PNG through the capture command. A second real browser editor loaded the original PNG, added a rectangle, arrow, and text, then downloaded another annotated PNG. The script verified that all three PNG files existed, had matching dimensions, and that both annotated images differed from the original. It also checked the source page title and screenshot dimensions.

All images and the temporary browser profile were created under `.factory/annotated-capture-smoke-*`. The script removed that temporary directory after the assertions passed. A post-run process check found no `smoke_annotated_capture.py` or test-owned Chromium process.

Secret scan: `gitleaks detect --source . --no-banner --redact` scanned 21 commits and reported `no leaks found`.
