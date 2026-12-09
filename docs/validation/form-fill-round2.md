# CSV 表单填写第二轮验收记录

验证日期为 2026-12-09。测试使用仓库自带的本地表单、CSV 和字段映射，并通过真实 Chromium 和 CLI 完成，不使用外部账号或线上表单。

## 全量测试

按 CI 流程安装开发依赖和 Chromium 后，完整 pytest 套件通过，共 `33 passed`，用时 `587.87` 秒。

```sh
UV_PROJECT_ENVIRONMENT=/tmp/browser-pilot-form-fill-round2-venv uv sync --extra dev
UV_PROJECT_ENVIRONMENT=/tmp/browser-pilot-form-fill-round2-venv uv run playwright install chromium
UV_PROJECT_ENVIRONMENT=/tmp/browser-pilot-form-fill-round2-venv uv run pytest -q
```

首次直接运行 `uv run pytest -q` 时，环境尚未安装项目及 `dev` 依赖，测试收集因缺少 `browser_pilot` 和 Playwright 失败。完成上述环境初始化后，全量测试通过。

## 真实浏览器 smoke

```sh
UV_PROJECT_ENVIRONMENT=/tmp/browser-pilot-form-fill-round2-venv python3 scripts/smoke-form-fill.py
```

烟测退出码为 `0`，脚本输出 `Form-fill smoke passed with the local authenticated form.`。预览阶段提交数保持为 0；执行阶段逐行提交三条 CSV 记录，报告中的状态均为 `submitted`，网页反馈与三条记录相符。另验证缺失必填邮箱的一行被报告为失败，后续有效行仍成功提交，报告保留两行结果。所有报告和浏览器配置均生成在临时目录中。
