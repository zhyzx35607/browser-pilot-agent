# 多步骤项目申请配方回放

这个示例使用 [`application.yaml`](application.yaml) 在本地项目申请页上回放一个多步骤表单。配方会填写申请人姓名和邮箱，进入第二步后选择方案并填写项目详情，提交表单，断言确认文案，提取确认信息，最后保存两张页面截图。

页面文件是 [`index.html`](index.html)。表单提交到 `/submit`，服务端需要接收 `POST` 请求并返回包含 `#confirmation` 和 `#confirmation-message` 的确认页。

## 安装依赖

在仓库根目录执行以下命令。`uv sync --extra dev` 安装项目及开发依赖；运行配方前，环境必须预先提供可启动的 Playwright Chromium。本文档和烟测复用已有运行时，不负责下载浏览器。

```sh
export UV_PROJECT_ENVIRONMENT="${TMPDIR:-/tmp}/venv"
uv sync --extra dev
```

请先确认预置的 Chromium 可以由 Playwright 启动。配方校验只读取 YAML，不会启动浏览器：

```sh
uv run browser-pilot recipe validate examples/recipe_replay/application.yaml
```

## 推荐运行方式

仓库提供的正式烟测会启动临时本地 fixture，fixture 同时提供 `index.html` 和支持 `POST /submit` 的回执接口，然后通过正式 CLI 创建、校验并回放配方。它还会核对提交字段、提取结果、CSV、截图和运行报告：

```sh
uv run python scripts/smoke_recipe_replay.py
```

脚本成功时会打印临时产物目录。该目录在脚本结束时自动删除，适合确认安装和代码改动是否可用。脚本不会访问外部网站。

不要用 `python -m http.server` 直接替代这个 fixture。静态服务器可以返回页面，却不能处理表单的 `POST /submit`，回放会在提交步骤失败。

## 手动回放

先准备一个同时满足以下条件的本地服务：提供本示例的 `index.html`，并在 `/submit` 接收表单字段 `name`、`email`、`plan`、`details`，返回带有确认元素的 HTML 页面。已有这样的服务时，可先校验配方，再用 `--url` 指定页面地址：

```sh
uv run browser-pilot recipe validate examples/recipe_replay/application.yaml

OUT="${TMPDIR:-/tmp}/browser-pilot-recipe-replay"
uv run browser-pilot recipe replay examples/recipe_replay/application.yaml \
  --url "http://127.0.0.1:8765/index.html" \
  --param "applicant_name=Recipe Smoke Applicant" \
  --param "email=recipe-smoke@example.test" \
  --param "plan=team" \
  --param "details=A real Browser Pilot recipe replay." \
  --out "$OUT"
```

`--param` 可以重复使用，键名必须对应配方中的 `{{param:键}}`。`--url` 只覆盖配方的首次导航地址，`--out` 指定本次运行报告、提取结果和截图的目录。

如果要把 YAML 导入配置目录并以命名配方运行，可执行：

```sh
PROFILE="${TMPDIR:-/tmp}/browser-pilot-recipe-profile"
uv run browser-pilot recipe create smoke-recipe-replay \
  --file examples/recipe_replay/application.yaml --profile "$PROFILE"
uv run browser-pilot recipe replay smoke-recipe-replay \
  --profile "$PROFILE" \
  --url "http://127.0.0.1:8765/index.html" \
  --param "applicant_name=Recipe Smoke Applicant" \
  --param "email=recipe-smoke@example.test" \
  --param "plan=team" \
  --param "details=A real Browser Pilot recipe replay." \
  --out "$OUT"
```

## 查看最近一次运行产物

手动回放使用上面的 `OUT` 目录时，可直接查看报告和结果文件：

```sh
find "$OUT" -maxdepth 1 -type f -printf '%f\n' | sort
```

成功运行应包含以下文件：

```text
report.md
confirmation.json
confirmation.csv
application-ready.png
application-submitted.png
```

`confirmation.json` 和 `confirmation.csv` 都应包含 `Application received`。`application-ready.png` 是提交前的完整页面，`application-submitted.png` 是确认页截图。`report.md` 记录每个步骤的状态和产物链接。

如果回放时指定了 `--profile`，同一条记录还会保存到 `<PROFILE>/run_history/<运行记录ID>/run.json`，其中 `<PROFILE>` 是该次回放使用的浏览器配置目录。回放成功或失败后，终端会打印运行记录 ID；使用同一个配置目录即可查看最近记录：

```sh
export BROWSER_PILOT_PROFILE="./browser-profile"
uv run browser-pilot recipe history list --profile "$BROWSER_PILOT_PROFILE"
uv run browser-pilot recipe history show <运行记录ID> --profile "$BROWSER_PILOT_PROFILE"
uv run browser-pilot recipe history open <运行记录ID> --profile "$BROWSER_PILOT_PROFILE"
```

`history show` 也支持 `--json`。`history open` 会优先打开 `run.html`、`run.md`、`report.html` 或 `report.md`，最后回退到 `run.json`。

烟测脚本使用临时目录并在结束时清理，因此不会留下可供后续查看的固定路径。需要保留某次记录时，请使用手动回放的 `--out` 指向仓库外的固定目录，例如 `results/recipe-replay`，然后打开该目录中的 `report.md`。截图和表单内容可能包含个人信息，分享前请检查文件内容。

