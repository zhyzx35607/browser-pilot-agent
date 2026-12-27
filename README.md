# Browser Pilot 浏览器任务助手

## 项目简介

Browser Pilot 是基于 Playwright 的浏览器任务工具，可重复执行网页数据提取、表单填写、附件下载、页面变化检查和失效链接审计；也支持复用本机 Chromium 登录会话。请仅用于本人有权访问和操作的网页。

## 功能亮点

- 生成网页表单字段地图，查看标签、类型、必填状态和页面坐标；在交互侧栏点击字段即可滚动定位并高亮对应控件。
- 使用 `form-json` 将网页表单字段导出为 JSON；字段记录包含 `label`、`name`、`type` 和 `value`，默认遮蔽 `password` 类型字段的值。
- 将常用填表内容保存为[本地模板](#保存并复用网页填表模板)，在真实网页上预览、修改单个字段或按 CSV 批量填入，不自动提交。
- 将一组网址批量拍成手机、平板和桌面截图，生成可按页面切换的中文离线预览册。
- 使用现有 Chromium 登录会话将网页完整打印为 PDF 阅读稿，附带页面标题和来源网址，便于阅读与分享。
- 批量打开多个网页并截取整页或指定 CSS 元素，生成带缩略图、页面标题、来源网址和采集时间的 HTML/PDF 证据包。
- 通过 `table-export` 预览网页中已加载的 HTML 表格，可从当前 Chromium 页面交互选择，也可用 CSS 选择器指定，并导出 CSV。
- 只读取当前已加载的表格内容；分页时仅点击明确指定的“下一页”控件。保留列顺序、中文、多行内容和空单元格，正确转义逗号与引号。
- 使用真实 Chromium 检查指定网页中渲染后的链接、同页锚点和跳转目标，并生成可点击 HTML 与 CSV 修复清单。
- 批量审计明确提供的网址，逐项显示访问状态，并将 HTTP 状态码、最终地址、页面标题和失败原因写入 CSV。
- 使用现有 Chromium 会话检查当前网页的常见可访问性问题，按严重程度展示元素定位信息，并导出 HTML、CSV 或 JSON 报告。
- 检查指定网页的浏览器控制台错误，并生成 Markdown 报告；报告中的查询参数和敏感请求头会脱敏。
- 复用持久化 Chromium 会话，支持需要登录的本人授权页面。
- 在浏览器会话中收藏当前页面并添加中文备注；之后可通过 `bookmark list` 查看收藏，用 `bookmark open` 在真实 Chromium 中重新打开，也可按编号删除。
- 在真实浏览器中录制页面跳转、点击、文本输入、下拉选择、等待和截图，编辑选择器或输入值后保存为命名配方；用 `recipe script` 预览或导出可独立运行的 Playwright Python 脚本。
- 将明确指定的文章地址保存为包含正文、配图和 Markdown 的离线阅读包。
- 使用 YAML 配方重复执行页面导航、等待、点击、填写、字段或表格提取和截图；提取结果可保存为 CSV 或 JSON。
- 在真实 Chromium 中手工登录后，将 Playwright Cookie 与本地存储保存为 `storage_state` 文件，查看保存路径和网站域名，并在后续任务中恢复登录状态。
- 保存桌面与手机视觉基线，改版后生成含滑动对比和差异高亮的离线报告。
- 在现有浏览器会话中截取网页，用框选、箭头和文字标注重点，保存标注 PNG 并保留原图供后续编辑。
- 提供 JSON/CSV 表单填写；批量填写支持列映射、提交前预览和逐行结果报告，另有附件下载、页面监控，以及网页截图保存和差异对比命令。

## 快速开始

以下步骤演示安装、本地配方运行、终端摘要和详细结果查看；业务操作只访问本地页面，无需网站账号，首次安装依赖和 Chromium 时可能需要联网。

### 安装

需要 Python 3.10 或更新版本、`uv` 和 Playwright Chromium。首次准备开发环境时运行：

```sh
uv sync --extra dev
uv run playwright install chromium
```

Linux 若缺少 Chromium 系统库，可改用 `uv run playwright install --with-deps chromium`。Ubuntu、macOS 和 Windows 的全新环境准备方式见[安装与快速运行](#安装与快速运行)。

首次在仓库根目录运行时，也可以粘贴下面这一行：它会安装项目依赖和 Chromium，再从仓库自带的本地表格页面导出 CSV；同目录还会生成 PNG 截图和 Markdown 报告。

```sh
uv sync --extra dev && uv run playwright install chromium && uv run browser-pilot extract examples/table_recipe.yaml --out "${TMPDIR:-/tmp}/browser-pilot-products.csv"
```

需要在一台没有项目缓存的 Ubuntu 机器上直接完成安装、表格提取和本地恢复验收时，可从仓库根目录复制[Ubuntu 冷环境复制即跑](#ubuntu-冷环境复制即跑)中的整段命令。

### 下载网页文件

配方执行期间，点击可以启动浏览器下载；下载文件会保存到 `recipe replay` 的 `--out` 目录，运行报告和运行记录也会汇总下载结果。下面用仓库自带的本地站点演示登录、下载和查看结果。

在一个终端启动示例站点，并保持运行：

```sh
uv run python examples/download_collector/server.py
```

在另一个终端创建包含登录和下载步骤的配方：

```sh
: "${TMPDIR:?请先设置 TMPDIR}"
RECIPE="$TMPDIR/browser-pilot-download.yaml"
OUT="$TMPDIR/browser-pilot-download-results"

cat > "$RECIPE" <<'YAML'
name: download-reports
steps:
  - navigate:
      url: http://127.0.0.1:8765/
  - fill:
      selector: 'input[name="username"]'
      value: demo
  - fill:
      selector: 'input[name="password"]'
      value: download
  - click:
      selector: 'button[type="submit"]'
  - click:
      selector: 'a[href="/attachments/quarterly-report"]'
      expect_download: true
  - click:
      selector: 'a[href="/region-a/report"]'
      expect_download: true
  - click:
      selector: 'a[href="/region-b/report"]'
      expect_download: true
YAML

uv run browser-pilot recipe validate "$RECIPE"
uv run browser-pilot recipe replay "$RECIPE" --out "$OUT"
```

配方通过 `expect_download: true` 等待对应点击启动下载。`--out` 目录根部会保存下载文件；同名文件会自动添加编号后缀，例如 `report.csv` 和 `report_2.csv`。查看文件、Markdown 报告和运行记录：

```sh
find "$OUT" -maxdepth 3 -type f -print
cat "$OUT/report.md"
cat "$OUT"/runs/*/run.json
```

`run.json` 中的 `downloads` 记录已保存文件及其路径，`download_status` 为 `completed`、`partial`、`failed` 或 `none`。没有触发下载且没有下载步骤失败时，`downloads` 和 `download_failures` 都为空，状态为 `none`；浏览器下载事件已触发但文件保存失败时，失败项会写入 `download_failures`，配方仍可完成。标记了 `expect_download: true` 的点击若未在等待时间内启动下载，则该配方步骤失败。

### 一键运行

在仓库根目录执行下面的命令，先校验再回放本地配方。`--out` 保存本次运行的报告、截图和提取结果，`--profile` 保存可查询的运行历史：

```sh
PROFILE="${TMPDIR:-/tmp}/browser-pilot-quickstart-profile"
OUT="${TMPDIR:-/tmp}/browser-pilot-quickstart-output"
PAGE="file://$(pwd)/examples/recipe_run_artifacts/request.html"

uv run browser-pilot recipe validate examples/recipe_run_artifacts/request.yaml
uv run browser-pilot recipe replay examples/recipe_run_artifacts/request.yaml \
  --url "$PAGE" --profile "$PROFILE" --out "$OUT"
```

### 运行摘要用法

回放结束时，终端会打印配方状态、每一步结果、执行报告路径、`运行记录 ID` 和 `运行记录` 路径。这段输出适合立即确认成功/失败并复制运行记录 ID；成功示例还会显示 `confirmation.json`、`confirmation.csv` 和截图等产物。

也可以用历史列表查看最近运行的摘要。把上一步终端中的 ID 赋给 `RUN_ID`（不要直接保留占位符）：

```sh
RUN_ID="从上一步复制的运行记录 ID"
uv run browser-pilot recipe history list --profile "$PROFILE"
```

列表按开始时间倒序显示运行记录 ID、配方、状态、时间、步骤数和 `run.json` 路径。

### 详细结果查看

使用同一个 `PROFILE` 和 `RUN_ID` 查看步骤、状态与产物，或取得完整 JSON：

```sh
uv run browser-pilot recipe history show "$RUN_ID" --profile "$PROFILE"
uv run browser-pilot recipe history show "$RUN_ID" --json --profile "$PROFILE"
uv run browser-pilot recipe history open "$RUN_ID" --profile "$PROFILE"
```

`show` 适合人工检查步骤，`show --json` 适合脚本读取；`open` 会优先打开运行记录中的 `run.html`、`run.md`、`report.html` 或 `report.md`，找不到报告时回退到 `run.json`。本地输出目录中的 `$OUT/report.md` 是可读报告，截图可核对执行时页面状态，`confirmation.json`/`confirmation.csv` 是配方提取结果，`runs/<运行记录ID>/run.json` 则是机器可读的运行摘要。失败运行还应查看 `failure.report.md` 和 `failure.png`。

### 冒烟验证

以下命令分别验证提取恢复流程、CI 风格的本地提取流程，以及运行摘要/历史查看入口。它们都需要已同步的依赖和可启动的 Chromium；默认把临时产物写入 `$TMPDIR`，不会访问外部站点：

```sh
bash scripts/smoke_extract_recovery.sh
uv run --no-sync python scripts/smoke_extract_ci_recovery.py
uv run python scripts/smoke_recipe_run_artifacts.py
```

其中 `smoke_recipe_run_artifacts.py` 会用真实 Chromium 回放本地配方，并检查 `history list`、`history show --json` 和 `history open` 是否能找到同一份运行报告。更完整的开发与 Ubuntu 验证清单见[开发与验证](#开发与验证)。

需要验收 wheel 安装而不是仓库源码导入时，可运行安装包烟测。它会在 `$TMPDIR` 下创建隔离环境、构建并非可编辑安装 wheel，再从中文名称的外部工作目录调用已安装 CLI，以本地 HTTP 页面和真实 Chromium 验证内置配方、兼容路径、`extract` 和首次 `demo`。需要能安装 Python 构建/运行依赖，并且现有 Playwright 浏览器缓存中已有 Chromium；烟测会复用 `PLAYWRIGHT_BROWSERS_PATH`（未设置时使用默认缓存），不会下载浏览器，也不会改动当前 Python 环境：

```sh
python scripts/smoke_browser_installed_recipes.py
```

每次运行都会在 `${TMPDIR:-/tmp}/browser-pilot-installed-*` 下保留唯一产物目录，包括 wheel、隔离环境、每条命令的完整参数和环境记录、stdout/stderr、运行报告及失败现场，便于复查。

## 安装与快速运行

### 前置条件

项目需要 Python 3.10 或更新版本。请先下载或克隆项目，并切换到包含 `pyproject.toml` 的仓库根目录；以下命令均在该目录执行。可直接用 `uv` 安装并管理 Python；Playwright Chromium 默认安装在当前用户的缓存目录，也可通过 `PLAYWRIGHT_BROWSERS_PATH` 指定位置。Ubuntu 上运行完整 CI 烟测还需要 PDF 文本检查、虚拟显示和桌面交互工具。

### Ubuntu 全新环境准备

下面的步骤准备与 CI 相同的 Python 3.12、项目依赖和 Chromium。`poppler-utils`、`xdotool` 和 `xvfb` 用于完整 Linux 烟测。

```sh
sudo apt-get update
sudo apt-get install --no-install-recommends -y curl python3 poppler-utils xdotool xvfb
curl -LsSf https://astral.sh/uv/install.sh | sh
. "$HOME/.local/bin/env"
uv python install 3.12

export UV_PROJECT_ENVIRONMENT="${TMPDIR:-/tmp}/venv"
export UV_CACHE_DIR="${TMPDIR:-/tmp}/uv-cache"
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$HOME/.cache/ms-playwright}"
uv sync --python 3.12 --extra dev
uv run playwright install --with-deps chromium
```

### Ubuntu 冷环境复制即跑

下面的单段命令从系统依赖开始，安装 Python 3.12、项目开发依赖和 Playwright Chromium，然后运行正式 `extract` 命令及两种本地提取恢复验收。请在仓库根目录的 Ubuntu shell 中粘贴；`sudo` 用于安装系统包，uv 缓存和临时产物都放在 `${TMPDIR:-/tmp}`，浏览器缓存保留在默认的 `$HOME/.cache/ms-playwright`。

```sh
set -euo pipefail

sudo apt-get update
sudo apt-get install --no-install-recommends -y curl python3 poppler-utils xdotool xvfb
curl -LsSf https://astral.sh/uv/install.sh | sh
. "$HOME/.local/bin/env"
uv python install 3.12

export UV_PROJECT_ENVIRONMENT="${TMPDIR:-/tmp}/venv"
export UV_CACHE_DIR="${TMPDIR:-/tmp}/uv-cache"
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$HOME/.cache/ms-playwright}"
uv sync --python 3.12 --extra dev
uv run playwright install --with-deps chromium

uv run browser-pilot extract examples/table_recipe.yaml \
  --out "${TMPDIR:-/tmp}/products.csv"
test -s "${TMPDIR:-/tmp}/products.csv"
test -s "${TMPDIR:-/tmp}/products.png"

bash scripts/smoke_extract_recovery.sh
uv run --no-sync python scripts/smoke_extract_ci_recovery.py
```

`extract --out` 必须指定以 `.csv` 或 `.json` 结尾的结果文件；上面的命令会在同一目录生成 `products.png` 和 `products.report.md`。`smoke_extract_recovery.sh` 会自行同步依赖并复用已安装的 Chromium，默认清理临时 HTTP 页面；`smoke_extract_ci_recovery.py` 只使用已同步的环境和可启动的 Chromium，并通过真实浏览器、配方回放及 `extract` 逐字段核对本地文章页面。

macOS 全新环境可用以下命令安装 `uv` 和 Python，再同步项目并安装 Chromium：

```sh
curl -LsSf https://astral.sh/uv/install.sh | sh
. "$HOME/.local/bin/env"
uv python install 3.12
uv sync --python 3.12 --extra dev
uv run playwright install chromium
```

Windows 全新环境先在 PowerShell 中安装 `uv`：

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

重新打开 PowerShell 后安装 Python、项目依赖和 Chromium：

```powershell
uv python install 3.12
uv sync --python 3.12 --extra dev
uv run playwright install chromium
```

在已有可启动 Chromium 的环境中可跳过浏览器安装步骤。本地验证会读取已配置的 `PLAYWRIGHT_BROWSERS_PATH`；未配置时使用 Playwright 当前用户的默认缓存目录。

### 使用 pip 的全新虚拟环境

也可使用 Python 自带的 `venv` 和 `pip`。在仓库根目录执行以下命令，会在系统临时目录新建并激活虚拟环境、安装项目及 Chromium，然后运行本地响应式烟测和单网址采集。下列激活命令适用于 Ubuntu 和 macOS。

```sh
venv_dir="${TMPDIR:-/tmp}/browser-pilot-responsive-venv"
python3 -m venv "$venv_dir"
. "$venv_dir/bin/activate"
python -m pip install -e .
python -m playwright install chromium
python scripts/smoke_responsive_screenshots.py
preview_dir="${TMPDIR:-/tmp}/browser-pilot-responsive-previews"
browser-pilot responsive-previews https://example.com/ --out "$preview_dir"
```

烟测默认将产物写入系统临时目录，也会遵循已设置的 `TMPDIR`。Ubuntu 若缺少 `venv` 模块，先运行 `sudo apt-get install python3-venv`；若缺少 Chromium 系统库，将浏览器安装命令改为 `python -m playwright install --with-deps chromium`。Windows 可在 PowerShell 中用 `$venvDir = Join-Path $env:TEMP 'browser-pilot-responsive-venv'` 创建临时目录下的环境，执行 `py -3 -m venv $venvDir` 和 `& "$venvDir\Scripts\Activate.ps1"`，随后运行上面的 `python -m pip` 及后续命令。

安装完成后，可运行仓库中的真实 `extract` 配方。它会读取本地表格示例，并在 `$TMPDIR` 下生成 CSV、PNG 截图和 Markdown 报告。

```sh
uv run browser-pilot extract examples/table_recipe.yaml \
  --out "${TMPDIR:-/tmp}/products.csv"
test -s "${TMPDIR:-/tmp}/products.csv"
test -s "${TMPDIR:-/tmp}/products.png"
```

### 在独立目录首次运行已安装包

以下 Bash 示例先从仓库根目录将项目安装为非可编辑发行包：

```sh
install_root="$(mktemp -d "${TMPDIR:-/tmp}/browser-pilot-first-install.XXXXXX")"
python3 -m venv "$install_root/venv"
"$install_root/venv/bin/python" -m pip install .
```

运行前须有与**该虚拟环境中的 Playwright 版本匹配**的 Chromium 缓存；若设置 `PLAYWRIGHT_BROWSERS_PATH`，请使用绝对路径，并在安装和运行时保持一致。缺少浏览器或升级后缓存失配时，用同一环境执行 `"$install_root/venv/bin/python" -m playwright install chromium`；Linux 缺少系统库时改用 `"$install_root/venv/bin/python" -m playwright install --with-deps chromium`。已有匹配缓存时不必重新安装，不要用另一个 `uv` 环境修复此虚拟环境。

继续在同一 Bash 会话执行以下命令，切换到源码外目录，通过已安装的入口运行帮助、本地表单 `demo`、链接采集和文章提取。业务页面均在本地，无需公网业务站点或账号：

```sh
(
  cd "$install_root"
  "$install_root/venv/bin/browser-pilot" --help
  "$install_root/venv/bin/browser-pilot" demo --out "$install_root/demo-output"
  article_url="$("$install_root/venv/bin/python" -c 'from pathlib import Path; print(Path("article.html").resolve().as_uri())')"
  cat > article.html <<HTML
<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<title>本地文章示例</title>
<table id="article-record">
  <thead><tr><th>标题</th><th>正文</th><th>来源</th></tr></thead>
  <tbody><tr>
    <td class="title">无需账号的本地文章</td>
    <td class="body">这段中文正文只在本地读取。</td>
    <td class="source"><a href="$article_url">来源链接</a></td>
  </tr></tbody>
</table>
</html>
HTML
  "$install_root/venv/bin/browser-pilot" run collect-links \
    --url "$article_url" --out "$install_root/links-output"
  "$install_root/venv/bin/browser-pilot" extract extract-article \
    --url "$article_url" --out "$install_root/article.json"
  cat "$install_root/links-output/links.json" "$install_root/article.json"
)
```

`demo` 通过临时本地 HTTP 表单演示提交，结果在 `demo-output/demo/`；`links-output/links.json` 包含来源链接，`article.json` 包含 `title`、`body`、`source_url`，同目录还生成 `article.png` 和 `article.report.md`。wheel 内置的 `collect-links` 和 `extract-article` 也支持 `recipes/collect-links.yaml` 与 `recipes/extract-article.yaml` 兼容路径，无需复制仓库配方。`extract-article` 要求页面具有示例中的 `#article-record` 表格结构，并非对任意文章页面通用。

### 仓库开发烟测

以下是仓库开发烟测，而非安装包的源码外验证；请回到仓库根目录执行。它使用当前项目环境，启动临时 HTTP 文章站，通过真实 Chromium 核验配方回放与正式 `extract` 的标题、正文及来源网址，不访问公网业务站点，也不会同步依赖或安装浏览器。需要同步项目依赖时，请使用下方的 `bash scripts/smoke_extract_recovery.sh`。

```sh
uv run --no-sync python scripts/smoke_extract_ci_recovery.py
```

### 最小冒烟

```sh
bash scripts/smoke_extract_recovery.sh
```

也可用一条命令验证配方回放与提取失败恢复。该脚本复用现有烟测，通过正式 CLI 和真实 Playwright Chromium 操作本地示例网页；依赖、缓存和临时文件放在 `$TMPDIR`，不会下载浏览器：

```sh
uv run python scripts/smoke_ci_recipe_recovery.py
```

若烟测报告找不到浏览器，可运行 `uv run playwright install chromium` 并确认 `PLAYWRIGHT_BROWSERS_PATH` 指向安装目录；Linux 因系统库缺失无法启动时，运行 `uv run playwright install --with-deps chromium`。`smoke_ci_recipe_recovery.py` 的配方回放临时报告会随烟测结束清理；`smoke_extract_recovery.sh` 每次默认创建唯一的 `${TMPDIR:-/tmp}/browser-pilot-extract-recovery-output.*` 目录，提取结果和报告分别写入其中的 `extracted.json` 与 `extracted.report.md`，避免并发烟测互相覆盖。可通过 `SMOKE_EXTRACT_RECOVERY_OUT_DIR` 指定固定输出目录以便保留产物。

### 失败恢复

- 先记录命令退出码和 stderr，再根据输出中的路径查看现场产物；不要只重复执行失败命令。
- 配方回放失败时，查看 `failure.report.md` 和 `failure.png`，确认失败步骤、已完成步骤以及页面当时的状态。截图可能包含登录信息或表单数据，分享前请检查并遮盖敏感内容。
- Browser Pilot 不会自动重放已完成步骤。重新运行前先确认先前的点击或提交是否已经生效，避免重复提交。
- 修正 YAML 后先校验，再手动重放；下面的命令演示如何保留提取烟测产物：

```sh
uv run browser-pilot recipe validate examples/recipe-failure/corrected.yaml
uv run browser-pilot recipe replay examples/recipe-failure/corrected.yaml \
  --url "file://$(pwd)/examples/recipe-failure/index.html" \
  --out "${TMPDIR:-/tmp}/browser-pilot-recipe-failure/corrected"

SMOKE_EXTRACT_RECOVERY_OUT_DIR="$PWD/results/extract-recovery" \
  bash scripts/smoke_extract_recovery.sh
```

完整的过期配方失败现场示例见[配方与其他命令](#配方与其他命令)。

一键验证表单字段地图会打开本地示例表单，通过真实 CLI 扫描字段，并在真实 Chromium 中点击字段地图定位长页面中的控件。

```sh
uv run --extra dev pytest -q tests/test_form_map_smoke.py
```

安装后可一键启动本地三页表格示例，并通过真实 Chromium 运行 `table-export` 验收：

```sh
uv run python scripts/smoke_table_export.py
```

烟测会检查预览、三页 CSV、单页上限、末页提示和重复页保护；详细的手动运行方式见下文“导出网页表格为 CSV”。

也可以通过本地示例网页和真实 Chromium 一键验证截图标注、PNG 保存与原图留存：

```sh
uv run python scripts/smoke_annotated_capture.py
```

一键验收 CSV 批量表单填写：测试会启动本地原创表单站点，通过真实 CLI 先预览 CSV，再用 Chromium 逐行提交，并核对网页反馈、行级 JSON 报告和服务端收到的记录：

```sh
uv run --extra dev pytest -q tests/test_form_fill_cli.py
```

一键验收本地表单模板。脚本会启动示例页面，通过真实 Chromium 创建模板、预览和填入字段，并检查执行结果。

```sh
python scripts/smoke_form_fill_template.py
```

## 生成表单字段地图并定位控件

`form-map` 打开网页并扫描表单字段，在终端列出字段 ID、标签、类型、必填状态和页面位置，同时将结果保存为 `results/form-map.json`。`--out` 可指定 JSON 文件路径，`--profile` 可指定浏览器配置。

```sh
uv run browser-pilot form-map https://example.com/request \
  --out results/request-fields.json --profile ./browser-profile
```

添加 `--interactive` 会打开带字段地图侧栏的 Chromium 窗口。点击侧栏中的字段，页面会滚动到对应控件并高亮，便于检查长表单。关闭浏览器标签页即可结束。省略网址时，使用 `--cdp-url` 连接已打开的 Chromium 并扫描当前标签页。

仓库附带中文长表单示例。先在一个终端启动本地网页服务。

```sh
python3 -m http.server 8765 --directory examples/form_map
```

在另一个终端打开交互视图，点击字段查看对应控件的位置。

```sh
uv run browser-pilot form-map http://localhost:8765/form.html --interactive
```

也可以先查看终端输出，再通过 `--locate` 传入实际字段 ID（例如 `field-1`）完成定位。下面的命令会保留交互页面供查看，定位结果会一并写入 JSON 文件。

```sh
uv run browser-pilot form-map http://localhost:8765/form.html
uv run browser-pilot form-map http://localhost:8765/form.html \
  --locate field-1 --interactive --out results/form-map.json
```

要扫描已经打开的 Chromium 当前页面，可启动带远程调试端口的浏览器，再运行 `uv run browser-pilot form-map --cdp-url http://127.0.0.1:9222 --interactive`。

运行 `uv run browser-pilot form-map --help` 可查看中文参数说明。`uv run --extra dev pytest -q tests/test_form_map_smoke.py` 覆盖字段扫描、JSON 输出与交互点击定位；`uv run python scripts/smoke_form_map_cdp.py` 使用独立临时 Chromium 验证 CDP 交互、关闭页面后退出和外部会话保留。[第二轮验收记录](docs/validation/form-map-round2.md)包含实际输出。

## 将网页表单字段导出为 JSON

`form-json` 使用真实浏览器读取指定本地页面或网页中的可见表单字段，并导出包含 `label`、`name`、`type`、`value` 的 JSON。隐藏字段和提交按钮不会导出；`password` 类型字段，以及字段名、ID、标签、占位提示或自动填充属性标记为密码、令牌、密钥等敏感信息的字段，其值默认会被遮蔽。可通过 `--out` 指定 JSON 文件路径；本地 HTML 文件请使用 `file://` 地址：

```sh
uv run browser-pilot form-json <本地或网页地址> --out results/form.json
```

运行真实浏览器烟测：

```sh
python scripts/smoke_form_json_export.py
```

## 将网页保存为 PDF 阅读稿

`page-export` 使用 Browser Pilot 现有的 Playwright 持久化 Chromium 会话打开网页，并打印完整页面。PDF 会附上页面标题和来源网址，适合阅读与分享；命令会在终端显示生成文件的完整路径。

在全新环境中，可从项目根目录复制以下命令安装依赖、准备 Chromium 并导出网页。页面默认使用 A4 纵向，并打印背景图形；`--landscape` 切换为 A4 横向，`--no-background` 可关闭背景图形。

```sh
export UV_PROJECT_ENVIRONMENT="${TMPDIR:-/tmp}/browser-pilot-page-export-venv"
export UV_CACHE_DIR="${TMPDIR:-/tmp}/browser-pilot-page-export-uv-cache"
uv sync
uv run playwright install chromium
uv run browser-pilot page-export "https://example.com/article" \
  --out "网页归档/article.pdf"
```

也可省略 `--out`，默认保存为当前目录下的 `网页阅读稿.pdf`。网址限定为单个网页；需要登录时，可复用已登录的配置目录。

```sh
uv run browser-pilot page-export https://example.com/ --out results/article.pdf
```

横向打印或关闭背景图形的示例：

```sh
uv run browser-pilot page-export "https://example.com/article" \
  --out "网页归档/横向文章.pdf" --landscape --no-background
```

需要登录的网页可先用同一浏览器配置完成登录，再导出。通过 `--profile` 指定配置目录，或设置 `BROWSER_PILOT_PROFILE` 复用共享配置；`--headed` 可显示 Chromium 窗口：

```sh
uv run browser-pilot page-export https://example.com/account \
  --profile ./browser-profile --headed --out results/account.pdf
```

不指定 `--out` 时，文件保存为当前目录下的 `网页阅读稿.pdf`。运行 `uv run browser-pilot page-export --help` 可查看简体中文参数、默认值和示例。

这项烟测会启动本地示例文章站点，通过真实 CLI 打开网页并生成 PDF，再检查文件可读取、页面标题、来源网址、页面末尾正文和终端显示的输出位置：

```sh
uv run --extra dev pytest -q tests/test_page_export_cli.py
```

以下真实浏览器烟测会从源码目录外调用已安装的 CLI，在中文和空格路径下生成 PDF，并核对多页正文、打印样式、背景图形、可点击链接、横向页面和失败清理。运行前需准备项目 Chromium 及 Poppler 的 `pdfinfo`、`pdftotext`、`pdftoppm` 命令；烟测产物会在临时目录中清理。

```sh
uv run python scripts/smoke_page_pdf_export.py
```

## 截取单个网页并生成报告

`page-snapshot` 使用 Chromium 打开指定网页，保存整页 PNG 截图，并默认在相同位置生成同名 Markdown 报告。例如，先启动仓库附带的本地截图示例站：

```sh
python3 -m http.server 8765 --directory examples/screenshot_gallery
```

然后在另一个终端运行命令；截图保存为 `results/page.png`，报告保存为 `results/page.md`：

```sh
uv run browser-pilot page-snapshot \
  http://127.0.0.1:8765/index.html --out results/page.png
```

可用 `--report` 指定 Markdown 报告路径；`--timeout` 设置页面加载与截图时限（毫秒），`--profile` 复用 Chromium 登录配置，`--headed` 显示浏览器窗口：

```sh
uv run browser-pilot page-snapshot http://127.0.0.1:8765/index.html \
  --out results/page.png --report results/page-report.md \
  --timeout 30000 --profile ./browser-profile --headed
```

## 按网址清单批量截取 PNG

`page-screenshots` 从 UTF-8 文本文件读取网址，每行一个网址，空行和以 `#` 开头的注释行会被忽略。它会在输出目录中按清单顺序保存编号 PNG，并在终端逐网址显示处理结果。部分网址失败时仍会报告各网址结果，命令以非零状态码结束。

例如，将多个网址写入 `urls.txt`：

```text
# 待截图页面
https://example.com/
https://example.com/about

https://example.com/contact
```

通过 `--urls-file` 指定清单，并用 `--out` 指定 PNG 输出目录：

```sh
uv run browser-pilot page-screenshots --urls-file urls.txt --out results/page-screenshots
```

需要复用 Chromium 登录状态时，在相关命令中使用相同的 `--profile` 配置目录：

```sh
uv run browser-pilot page-screenshots --urls-file urls.txt \
  --out results/page-screenshots --profile ./browser-profile
```

通过真实 Chromium 运行本地端到端烟测：

```sh
uv run python scripts/smoke_page_screenshots.py
```

## 按网址清单批量保存 PDF 阅读稿

`page-pdfs` 从网址清单逐项打开网页并保存 PDF。清单每行填写一个网址，空白行和以 `#` 开头的注释行会被忽略。PDF 按清单顺序在输出目录中编号保存，终端逐项报告处理结果；单个网址失败不会中断后续处理，但只要有失败，命令最终会以非零状态码结束。

例如，将多个网址写入 `urls.txt`：

```text
# 待保存为 PDF 的页面
https://example.com/
https://example.com/about

https://example.com/contact
```

通过 `--urls-file` 指定清单，并用 `--out` 指定 PDF 输出目录：

```sh
uv run browser-pilot page-pdfs --urls-file urls.txt --out results/page-pdfs
```

需要复用 Chromium 登录状态时传入 `--profile`；`--timeout` 设置页面加载时限（毫秒），`--headed` 显示浏览器窗口：

```sh
uv run browser-pilot page-pdfs --urls-file urls.txt \
  --out results/page-pdfs --profile ./browser-profile --timeout 30000 --headed
```

## 批量截图并导出网页证据包

`evidence-capture` 可一次接收多个网址。默认截取每个页面的完整内容并生成 PDF 和 HTML 结果页，截图保存在输出目录的 `images/` 子目录。HTML 页面提供截图缩略图、页面标题、来源网址和采集时间，并链接回原始网页。

```sh
uv run browser-pilot evidence-capture \
  https://example.com/research https://example.com/report \
  --out results/evidence-capture
```

指定 `--selector` 后，每个页面只截取匹配的 CSS 元素。默认会同时生成 PDF 与 HTML 结果页；将 `--format` 设为 `html` 可只生成 HTML：

```sh
uv run browser-pilot evidence-capture \
  https://example.com/research https://example.com/report \
  --selector "main" --out results/evidence-capture
```

输出目录的 `images/` 子目录包含按顺序编号的 PNG 截图。默认生成 `evidence.html` 和 `evidence.pdf`；指定 `--format html` 后只生成 HTML。使用 `--profile` 复用持久化 Chromium 登录配置，`--headed` 显示浏览器窗口，`--timeout` 设置页面加载与截图时限。运行 `uv run browser-pilot evidence-capture --help` 可查看完整的中文参数说明。

仓库附带中文截图示例页面。启动本地示例站后，传入其中两个页面即可生成多页证据包：

```sh
python3 -m http.server 8765 --directory examples/screenshot_gallery

uv run browser-pilot evidence-capture \
  http://127.0.0.1:8765/index.html \
  http://127.0.0.1:8765/studio.html \
  --out results/evidence-capture
```

可在浏览器中打开 `results/evidence-capture/evidence.html` 查看截图缩略图和原始网页链接，也可使用 `results/evidence-capture/evidence.pdf` 归档或分享。

通过精简功能测试可在本地示例页上验证批量 PDF 与 CSS 元素 HTML 截图导出：

```sh
uv run --extra dev pytest -q tests/test_evidence_capture_cli.py
```

## 保存并复用已登录会话

`session save` 会启动真实 Playwright Chromium。你可以在打开的浏览器中手工登录，完成后回到终端按 Enter，Browser Pilot 会将当前上下文的 Playwright `storage_state`（Cookie 和本地存储）保存为 JSON 文件，并在终端显示文件路径和状态中包含的网站域名。之后可以按会话名称重新打开检查登录，也可以在启动 YAML 浏览任务时直接指定该 JSON 文件。

会话状态文件包含可复用的登录凭据，请像密码一样保管，不要提交到版本库或分享给他人。Browser Pilot 会将状态文件限制为仅当前用户可读写。

如果希望直接导出到自己指定的 Playwright 状态文件，可使用 `session export`。完成登录并在终端按 Enter 后，浏览器关闭，JSON 文件会保存到指定路径。运行任务时将 `recipes/account.yml` 换成自己的 YAML 任务文件：

```sh
uv run browser-pilot session export ./account-state.json \
  --url https://example.com/login

# 在 YAML 浏览任务中重新载入刚导出的状态
uv run browser-pilot run recipes/account.yml \
  --storage-state ./account-state.json --out results/account
```

以下示例使用独立浏览器配置目录。所有会话命令和后续任务都设置相同的 `BROWSER_PILOT_PROFILE`，以便找到同一份会话数据：

```sh
export BROWSER_PILOT_PROFILE="./browser-profile"

# 打开登录页，在 Chromium 中完成登录后回到终端按 Enter 保存
uv run browser-pilot session save account --url https://example.com/login

# 查看已有会话名称和最后更新时间
uv run browser-pilot session list

# 用已保存状态重新打开账户页，确认网站仍保持登录
uv run browser-pilot session load account --url https://example.com/account

# 运行 YAML 浏览任务时恢复该会话
uv run browser-pilot run recipes/account.yml --session account \
  --out results/account

# 也可以复制 session save 输出的 JSON 文件路径，按文件直接加载
uv run browser-pilot run recipes/account.yml \
  --storage-state "$BROWSER_PILOT_PROFILE/saved_sessions/account.json" \
  --out results/account

# 不再需要时删除会话
uv run browser-pilot session delete account
```

示例中的状态文件位于 `$BROWSER_PILOT_PROFILE/saved_sessions/account.json`，也可以直接复制 `session save` 输出的完整路径。`--storage-state` 可加载任意现有 Playwright 状态 JSON，`run`、`extract` 与 `recipe run` 均支持此参数。使用 `--session` 按名称加载时，可通过 `--profile` 或 `BROWSER_PILOT_PROFILE` 指定配置目录。命名会话保存在该目录的 `saved_sessions/` 子目录中，列表显示的更新时间使用 UTC 时区。

在支持图形界面的环境中，可运行本地真实浏览器烟测。它会在本地示例站点手工登录，分别验证命名会话与导出文件，并在关闭导出浏览器后通过 `--storage-state` 重新载入文件、访问受保护页面；同时检查状态文件权限、保存路径和网站域名，以及会话列表和删除：

```sh
xvfb-run -a uv run python scripts/smoke_saved_sessions.py
```

该烟测需要 `xvfb-run` 和 `xdotool`，会在临时目录创建示例站点和浏览器配置，结束后自动清理。

## 收藏浏览器会话中的页面

`bookmark` 在持久化 Chromium 配置中保存页面地址、标题和可选备注。运行 `save` 后会打开真实浏览器；可以在页面中继续点击、导航或登录，停留到要收藏的页面后按 Enter 保存。省略 `--url` 时可从空白页开始导航，提供 `--url` 时则先打开指定页面。列表、删除和重新打开操作都需要使用相同的浏览器配置目录（`--profile` 或 `BROWSER_PILOT_PROFILE`），因此可以跨 CLI 调用继续使用同一批收藏。

先启动和端到端烟测使用相同的本地示例网页：

```sh
python3 -m http.server 8765 --directory examples/session_bookmarks
```

在另一个终端准备并复用一个配置目录，先收藏第一页，再收藏第二页：

```sh
bookmark_profile="./browser-profile"
uv run browser-pilot bookmark save \
  --url http://127.0.0.1:8765/page-one.html --note "第一处重要页面" \
  --profile "$bookmark_profile"
uv run browser-pilot bookmark save \
  --url http://127.0.0.1:8765/page-two.html --note "稍后继续阅读" \
  --profile "$bookmark_profile"
```

浏览器会显示页面供继续操作；每次到达要保存的页面后，在运行该命令的终端按 Enter 完成收藏。随后查看列表，并将要操作的收藏 ID 原样复制到 `bookmark_id`：

```sh
uv run browser-pilot bookmark list --profile "$bookmark_profile"
bookmark_id="从收藏列表复制的实际 ID"
uv run browser-pilot bookmark open "$bookmark_id" --profile "$bookmark_profile"
uv run browser-pilot bookmark delete "$bookmark_id" --profile "$bookmark_profile"
```

`open` 会在真实 Chromium 中导航到收藏地址，并保持浏览器打开以便接着操作；完成后在终端按 Enter 结束。自动化时可对带 `--url` 的 `save` 命令或 `open` 命令使用 `--headless`，此时不会显示浏览器，也不能在页面中手动导航。收藏数据保存在对应配置目录的 `session-bookmarks.json` 中；需要在多个命令间共享收藏时，请始终使用相同的 `--profile`，或统一设置 `BROWSER_PILOT_PROFILE`。

可用一条命令启动本地示例网页，并通过真实 Playwright Chromium 运行收藏、列表和重新打开流程：

```sh
uv run python scripts/smoke_session_bookmarks.py
```

脚本会收藏两个本地页面并填写中文备注，核对列表中的页面地址、备注和编号，再重新打开第二页并确认到达目标页面。

## 检查网页可访问性

推荐使用 `accessibility-report` 检查网页。它通过持久化 Playwright Chromium 会话检查渲染后的页面，发现缺少替代文本或可访问名称、文字对比度不足、缺少文档语言、标题或主区域、标题层级跳跃等常见问题。HTML 报告按页面区域归组，可按问题类型筛选；每条问题都提供受影响元素的 CSS 选择器，便于定位和修复。HTML 输出同时生成 CSV，也可将 `--out` 指向 `.json` 文件导出机器可读报告。

```sh
uv run browser-pilot accessibility-report https://example.com/ \
  --out results/accessibility-report.html
```

检查需要登录的页面时，先用相同的 `--profile` 或 `BROWSER_PILOT_PROFILE` 保存并复用 Chromium 登录状态。对比度检查使用浏览器计算后的文字与背景颜色；图片或渐变背景上的文字无法可靠评估。

`accessibility-review` 是旧命令，仍可用于兼容原有工作流；它支持按严重程度筛选。命令行接受 `critical`、`serious`、`moderate`、`minor` 英文级别，也接受 `紧急`、`严重`、`警告`、`提示` 中文级别；其中 `严重` 会同时筛选 `critical` 和 `serious`。JSON 中保留 `critical`、`serious`、`moderate`、`minor` 机器级别：

```sh
uv run browser-pilot accessibility-review https://example.com/ \
  --severity serious --out results/serious-issues.html

uv run browser-pilot accessibility-review https://example.com/ \
  --severity critical --profile ./browser-profile --headed --launch \
  --out results/critical-issues.html
```

可通过 `uv run browser-pilot accessibility-review --help` 查看旧命令的完整参数。

运行本地示例网页，通过真实 CLI 生成报告，并核对问题定位及修复建议：

```sh
python scripts/smoke_accessibility_report.py
```

烟测输出默认保存在 `$TMPDIR/browser-pilot-accessibility-report-smoke/`。此检查基于常见页面规则提供修复线索，不能替代完整的无障碍审计。

## 检查浏览器控制台错误

`console-errors` 使用 Chromium 打开指定网址，并将本次检查采集到的浏览器控制台错误与页面异常写入 Markdown 报告。通过 `--out` 指定报告文件（默认路径为 `results/console-errors.md`）：

```sh
uv run browser-pilot console-errors https://example.com/ \
  --out results/console-errors.md
```

可用 `--timeout` 设置超时（毫秒），用 `--headed` 显示浏览器窗口，或用 `--profile` 复用浏览器配置：

```sh
uv run browser-pilot console-errors https://example.com/ \
  --out results/console-errors.md --timeout 30000 \
  --headed --profile ./browser-profile
```

报告中的网址查询参数和敏感请求头会脱敏。报告仍可能包含网页错误信息，分享前请检查内容。

## 检查网页失效链接

`check-links` 只扫描命令中明确提供的来源页面，不会从链接继续遍历整个网站。命令使用真实 Chromium 读取页面渲染后的链接，并在来源页网络空闲时或短暂等待超时后开始检查；它也会复用 Browser Pilot 的持久化浏览器会话。需要登录时，先在浏览器中完成登录并保存会话，再通过同一个 `--profile` 运行检查。

可以在命令行直接指定一个或多个来源页面：

```sh
uv run browser-pilot check-links \
  https://example.com/ https://example.com/help \
  --out results/link-check
```

也可以将网址逐行放入 UTF-8 文件，再一次检查：

```text
https://example.com/
https://example.com/help
```

```sh
uv run browser-pilot check-links --urls-file urls.txt \
  --out results/link-check
```

例如，指定 `--out results/link-check` 后，会在该目录生成 `report.html` 和 `report.csv`。HTML 报告保留来源页面、链接文字、页面中的原始地址、解析后的目标及最终跳转目标，并提供可点击的来源和目标链接；CSV 清单导出相同字段，便于筛选和分派修复。结果区分“正常”“确认失效”“需要登录”“请求受限”“网络不可达”和“未检查”。“确认失效”表示非身份验证或访问限制类 HTTP 4xx/5xx 响应，或目标锚点不存在；HTTP 401/407 表示“需要登录”，HTTP 403/429 表示“请求受限”。报告会提示复核网络错误后再修复。

需要检查需登录的页面时，先在浏览器中登录并保存会话，再使用同一个 `--profile` 检查；也可以用 `BROWSER_PILOT_PROFILE` 指定共享配置目录。`--headed` 只显示检查窗口，不会暂停等待手动登录；`--launch` 会在检查结束后打开 HTML 报告：

```sh
uv run browser-pilot check-links https://example.com/account \
  --profile ./browser-profile --headed --launch --out results/account-links
```

运行仓库附带的原创本地示例站点，其中包括正常链接、相对地址、JavaScript 动态生成的链接、重定向、404 页面、有效同页锚点和错误锚点：

```sh
python3 examples/link_check/server.py
```

在另一个终端检查示例首页并自动打开报告：

```sh
uv run browser-pilot check-links http://127.0.0.1:8765/ \
  --out results/link-check --launch
```

可通过 `uv run browser-pilot check-links --help` 查看简体中文参数说明。详情见 [`examples/link_check/README.md`](examples/link_check/README.md)。

## 批量审计网址

`audit-urls` 使用真实 Chromium 逐项打开明确提供的网址，不会递归发现其他页面。它会在终端逐项显示审计结果和耗时，并将每个网址的访问状态、HTTP 状态码、导航后的最终地址、页面标题和失败原因写入 CSV。命令复用 Browser Pilot 的持久化 Chromium 登录会话；需要登录时，先使用同一个 `--profile` 完成登录并保存会话。

可直接在命令行提供一个或多个网址，并指定 CSV 输出位置和浏览器配置目录：

```sh
uv run browser-pilot audit-urls \
  https://example.com/ https://example.com/account \
  --csv results/url-audit.csv --profile ./browser-profile
```

也可以将网址逐行保存到 UTF-8 文本文件，再使用 `--urls-file` 批量读取：

```text
https://example.com/
https://example.com/account
```

```sh
uv run browser-pilot audit-urls --urls-file urls.txt \
  --csv results/url-audit.csv --profile ./browser-profile \
  --timeout 30000 --headed
```

`--timeout` 的单位为毫秒，`--headed` 可显示 Chromium 窗口。CSV 包含 `url`、`status`、`http_status`、`final_url`、`title`、`error` 和 `duration_ms` 字段；失败时可根据 `error` 查看原因，`duration_ms` 记录逐项加载耗时（毫秒）。运行 `uv run browser-pilot audit-urls --help` 可查看完整参数说明。

## 定期检查网页文字变化

`网页监控` 会用真实 Chromium 重新采集保存目标中的可见文字，将本次内容与已保存基准比较，并生成可分享的 HTML 与 Markdown 报告。首次添加目标会保存基准内容；每次检查的两种报告都包含页面地址、检查时间、检查前基准和本次内容，以及新增、删除和变化的文字。检查不会自动覆盖基准，确认变更后可运行 `确认` 更新基准。需要登录的页面可通过 `--配置目录` 指定已登录的持久化 Chromium 配置。

可用仓库中的本地商品页快速体验。先启动示例网页：

```sh
python3 -m http.server 8765 --directory examples/page_watch
```

在另一个终端保存检查目标。`添加` 会立即通过 Chromium 采集页面文字并保存为基准：

```sh
uv run browser-pilot 网页监控 添加 notebook-price \
  http://127.0.0.1:8765/ --选择器 '#watch-content'
```

先运行一次检查确认内容未变化。然后编辑 `examples/page_watch/index.html` 中 `#watch-content` 区域的价格、商品说明或优惠文字，再次检查并将 HTML 与 Markdown 报告写入结果目录：

```sh
uv run browser-pilot 网页监控 检查 notebook-price \
  --报告 results/notebook-price.html
```

报告文件分别为 `results/notebook-price.html` 和 `results/notebook-price.md`。省略 `--报告` 时，两份报告保存在 Browser Pilot 数据目录。`确认` 可将当前页面设为新的基准，`列表` 查看已保存目标，`删除` 移除目标。`uv run browser-pilot 网页监控 --help` 可查看完整命令说明。

通过真实 CLI 与 Chromium 运行本地端到端烟测，可验证页面变更与两种报告内容：

```sh
uv run python scripts/smoke-page-watch.py
```

## 响应式网页预览册

`responsive-previews` 在 `browser_pilot/cli.py` 的 `build_parser()` 中注册并分派；安装命令入口由 `pyproject.toml` 的 `[project.scripts]` 定义。运行 `uv run browser-pilot responsive-previews --help` 可查看简体中文参数说明。

一键启动原创双页演示站、调用真实 CLI 并在断网浏览器中检查预览册：

```sh
uv run python scripts/smoke_responsive_previews.py
```

结果保存在 `results/responsive-preview-smoke/`。用浏览器打开其中的 `index.html`，选择页面后即可并排查看手机、平板和桌面效果，点击截图打开原尺寸 PNG。复制整个输出目录即可离线分享。

2026-12-08 实测命令 `uv run python scripts/smoke_responsive_previews.py --out /tmp/browser-pilot-responsive-smoke-round2` 退出码为 `0`。两个原创页面通过手机、平板和桌面预设生成 6 张整页 PNG，另一个 404 页面显示明确失败；脚本还生成 `360x640` 自定义首屏截图，并在断网 Chromium 中切换页面、加载本地原图和打开 PNG 链接。

以下命令会运行响应式截图与离线预览的完整烟测。

```sh
python scripts/smoke_responsive_screenshots.py
```

脚本使用当前 Python 调用正式 `responsive-previews` CLI，启动原创双页站并检查手机、平板和桌面的导航与布局，验证 PNG 尺寸、页面标题、网址和采集时间，再以 `file://` 在断网 Chromium 中切换预览并打开原图。它还验证 `360x640` 自定义首屏，以及 HTTP 404 对应的中文失败信息和 CLI 退出码 `1`。默认产物保存在临时目录并打印路径；可用 `--out "results/响应式截图 烟测"` 指定保留网址文件、PNG、预览册和 CLI 退出码记录的目录。

可直接采集一个 HTTP 或 HTTPS 网页并生成预览册。

```sh
uv run browser-pilot responsive-previews https://example.com/ --out results/previews
```

离线查看时，用浏览器打开 `results/previews/index.html`。分享时只需复制 `index.html`、`images/` 和 `manifest.json`，不要复制可能保存登录状态的 `.browser-profile/`。

批量采集支持 UTF-8 网址文件。将网址逐行写入 `urls.txt`，文件可包含空行和以 `#` 开头的注释。

```text
https://example.com/
https://example.com/pricing
```

```sh
uv run browser-pilot responsive-previews urls.txt --out results/previews
```

默认采集全页，三种视口分别为手机 `390x844`、平板 `820x1180`、桌面 `1440x900`，图片像素倍率为 1。使用 `--first-screen` 采集首屏，图片宽高与视口一致。全页模式的图片高度随页面内容增加，预览册和 `manifest.json` 同时记录视口尺寸、实际图片尺寸和采集时间。

仅选择部分预设，或重复指定自定义视口：

```sh
uv run browser-pilot responsive-previews urls.txt \
  --preset mobile --preset desktop --first-screen --out results/first-screen

uv run browser-pilot responsive-previews urls.txt \
  --viewport 小屏=360x640 --viewport 宽屏=1600x1000 \
  --full-page --out results/custom
```

单独使用 `--viewport` 时采集指定的自定义尺寸，和 `--preset` 一起使用时合并采集。`--timeout` 设置单次加载或截图的毫秒时限，`--headed` 显示浏览器，`--launch` 在采集结束后打开预览册。未传入 `--profile` 且未设置 `BROWSER_PILOT_PROFILE` 时，浏览器配置保存在本次输出目录内。需要复用登录状态时，传入与其他浏览器命令相同的 `--profile`，也可通过 `BROWSER_PILOT_PROFILE` 指定共享配置目录。

无法访问、HTTP 错误或超时会在对应视口显示中文失败提示，并保留其他页面的成功截图。全部成功时退出码为 `0`，包含采集失败时为 `1`，参数、文件或浏览器启动出错时为 `2`。

## 网页截图画廊

`screenshots` 从 UTF-8 网址清单逐行读取地址；空行和以 `#` 开头的注释行会被忽略。每个网址都会分别拍摄桌面和手机全页截图，并生成可离线浏览的画廊。将下列内容保存为 `urls.txt`：

```text
# 待检查页面
https://example.com/
https://example.com/pricing
https://example.com/contact
```

```sh
uv run browser-pilot screenshots urls.txt \
  --out results/gallery --desktop 1440x900 --mobile 390x844
```

`--out` 指定画廊及截图输出目录，默认为 `results/gallery`。画廊写入 `<目录>/index.html`，PNG 原图保存在 `<目录>/images/`。桌面视口默认 `1440x900`，手机视口默认 `390x844`；可分别用 `--desktop 宽x高`、`--mobile 宽x高` 调整，例如 `--desktop 1280x800 --mobile 430x932`。画廊按页面显示桌面与手机截图、网页标题、原网址和拍摄时间，点击截图可打开原图。命令会打印索引路径；有页面拍摄失败时，会逐视口报告失败网址和原因，并以非零状态码结束。顶部的“选择两张截图生成差异图”区域可在本机选择改动前后的 PNG 并生成差异图；选图和生成均在当前浏览器中完成，不会上传图片。

添加 `--launch` 可在采集后尝试用默认浏览器打开画廊；若省略此参数，或系统无法自动打开，可手动在浏览器中打开 `<目录>/index.html`：

```sh
uv run browser-pilot screenshots urls.txt --out results/gallery --launch
```

每个视口的 HTTP 错误、页面加载或截图错误（包括超时）都会在画廊对应位置显示中文失败说明；其余成功截图仍会保留，画廊也会照常生成。所有视口均成功时退出码为 `0`，任一视口失败时为 `1`；网址清单、参数或浏览器启动等命令级错误返回 `2`。需要登录的页面可先通过带 `--headed` 的浏览器命令登录，再对画廊命令使用相同的 `--profile`；省略 `--profile` 时沿用 `BROWSER_PILOT_PROFILE` 或默认配置：

```sh
uv run browser-pilot screenshots urls.txt --out results/gallery \
  --profile ./browser-profile --headed
```

运行仓库附带的三页响应式示例站并自动拍摄、打开画廊：

```sh
python3 -m http.server 8765 --directory examples/screenshot_gallery
```

在另一个终端执行：

```sh
uv run browser-pilot screenshots examples/screenshot_gallery/urls.txt \
  --out results/screenshot-gallery --launch
```

运行精简的真实 CLI 烟测。脚本会启动本地网页，并通过正式 `screenshots` 命令与当前环境已安装的 Chromium 验证桌面和手机 PNG、画廊标题和网址，以及 HTTP 404 的中文失败信息。含失败页时，CLI 的预期退出码为 `1`；验证全部通过后，烟测脚本返回 `0`。所有临时文件都会自动清理：

```sh
python scripts/smoke_page_capture_gallery.py
```

需要进一步检查画廊的视口布局与原图链接时，可运行完整浏览器烟测。它会拍摄三张示例页面和一个预期失败的网址；默认产物目录为 `results/screenshot-smoke`，若目录已存在会先清理，可用 `--out` 指定其他目录，也可添加 `--launch` 打开画廊：

```sh
uv run python scripts/smoke_screenshot_gallery.py
```

## 保存网页截图并比较变化

`screenshot-compare save` 使用 Playwright 打开指定网页并保存 PNG，同时在旁边保存 JSON 页面信息，记录页面标题、导航后的最终网址、截图路径和尺寸。默认 JSON 与 PNG 使用相同文件名主体（例如 `page.png` 对应 `page.json`）；可用 `--info-out` 指定其他路径。命令复用 Browser Pilot 的持久化 Chromium 配置；需要登录时指定 `--profile`，也可设置 `BROWSER_PILOT_PROFILE`。`--headed` 显示浏览器窗口，`--first-screen` 只截首屏，省略时截取整页。成功后终端会打印 PNG、JSON 的完整路径、标题和最终网址；页面加载失败、截图超时或文件无法写入时会显示对应错误。

一键打开网页并保存截图与页面信息：

```sh
uv run browser-pilot screenshot-compare save \
  https://example.com/account --profile ./browser-profile \
  --out results/page-capture/account.png
```

上例会生成 `results/page-capture/account.png` 和 `results/page-capture/account.json`。若要将信息文件放在其他位置，可添加 `--info-out results/page-capture/account-info.json`。

`uv run python scripts/smoke_page_capture.py` 会启动本地测试网页，使用正式 CLI 和真实 Chromium 验证重定向后的最终网址、页面标题、PNG 截图及 JSON 信息文件。

若要比较页面更新前后的截图，可在两次保存后继续使用以下命令：

在页面改动前后分别运行截图命令，使用相同的网址、视口和配置目录：

```sh
uv run browser-pilot screenshot-compare save \
  https://example.com/account --profile ./browser-profile \
  --out results/page-change/before.png
# 网页更新后，再对同一网址截图
uv run browser-pilot screenshot-compare save \
  https://example.com/account --profile ./browser-profile \
  --out results/page-change/after.png
uv run browser-pilot screenshot-compare compare \
  results/page-change/before.png results/page-change/after.png \
  --out results/page-change/report --launch
```

比较结果目录会保存 `side-by-side.png`、以红色标出变化像素的 `diff.png`、可离线打开的 `report.html`，以及记录图片尺寸和变化像素数量的 `manifest.json`。命令中的 `--launch` 会在浏览器中打开报告，省略时可手动打开 `report.html`。报告展示两次截图及生成的差异图，也提供前后截图选择框，可分别选择本机保存的前后 PNG，点击“生成差异图”后预览红色高亮结果，再点击“下载差异图 PNG”保存。选图和生成都在当前浏览器中处理，图片不会上传。默认视口为 `1280x800`，默认截取整页；要比较首屏时，两次截图都添加 `--first-screen`，要调整尺寸时两次都使用相同的 `--viewport 宽x高`。

如果改版前后的页面位于不同网址，可以用 `urls` 一次采集两页并生成相同格式的报告，无需先手动保存截图。以下本地演示页面分别展示基线版和改版版。先在一个终端启动静态服务器：

```sh
python3 -m http.server 8765 --directory examples/visual_compare
```

在另一个终端运行直接比较命令：

```sh
uv run browser-pilot screenshot-compare urls \
  http://127.0.0.1:8765/ http://127.0.0.1:8765/v2.html \
  --out results/page-change/url-report --viewport 960x640 --launch
```

`urls` 默认截取整页；添加 `--first-screen` 可只截首屏。需要登录时可传入 `--profile`，`--headed` 会显示浏览器窗口，`--timeout` 可调整每个页面的加载和截图时限。该命令按像素比较，动画、时间戳、随机推荐内容或远程内容的变化也可能被标红并计入变化像素，变化比例不表示语义或严重程度。测试时可固定数据并停用动画，或等页面内容稳定后再采集，以减少无关差异。

拍摄需要登录的网页时，先在目标配置中登录，并在两次截图时指定相同的配置目录：

```sh
uv run browser-pilot screenshot-compare save https://example.com/account \
  --profile ./browser-profile --headed --out results/account-before.png
uv run browser-pilot screenshot-compare save https://example.com/account \
  --profile ./browser-profile --headed --out results/account-after.png
uv run browser-pilot screenshot-compare compare \
  results/account-before.png results/account-after.png \
  --out results/account-change --launch
```

运行本地网页烟测可自动启动示例站，在完全相同的本地网址 `http://127.0.0.1:<端口>/compare-me` 上先后进行两次真实浏览。页面会在两次浏览之间切换为改版状态，再由 CLI 比较截图并确认差异图确实标出了变化：

```sh
uv run python scripts/smoke_screenshot_compare.py
```

烟测结果保存在 `results/screenshot-compare-smoke/`。运行 `uv run browser-pilot screenshot-compare --help` 可查看子命令参数。

## 截取网页并标注重点区域

`annotated-capture` 使用 Playwright 打开网页并截取画面，随后在浏览器标注编辑页中用框选、箭头和文字说明标出重点。选择“框选”或“箭头”后，在截图上拖动即可添加标注；选择“文字”，输入说明并点击截图即可放置文字。可以撤销最近一次标注。点击“保存 PNG”后，带标注的图片会保存到 `--out` 指定的位置，原始截图也会单独保留，方便之后继续编辑。

```sh
uv run browser-pilot annotated-capture https://example.com \
  --out results/issue.png
```

默认会将原始截图保存为标注图同目录下的 `issue-原图.png`。可通过 `--original` 指定原图路径；如需复用已登录的 Chromium 会话，使用相同的 `--profile` 配置目录：

```sh
uv run browser-pilot annotated-capture https://example.com/account \
  --out results/account-issue.png \
  --original results/account-original.png \
  --profile ./browser-profile
```

默认截取整页；只需当前可见区域时添加 `--first-screen`。使用 `--timeout` 可调整网页加载和截图时限，单位为毫秒。需要截图已登录页面时，先使用对应的 `--profile` 登录并保存会话，之后标注时指定同一配置目录。

之后可直接重新打开原图继续标注，并将更新后的标注图保存到另一个路径：

```sh
uv run browser-pilot annotated-capture \
  --edit results/account-original.png \
  --out results/account-issue-updated.png
```

运行 `uv run browser-pilot annotated-capture --help` 可查看所有参数。标注编辑页打开后，命令会等待用户点击“保存 PNG”，随后将下载图片写入 `--out` 指定的文件，并在终端显示标注图和原图路径。

运行本地示例页面并通过真实 Playwright 浏览器完成截图、标注和 PNG 保存烟测：

```sh
uv run python scripts/smoke_annotated_capture.py
```

## 保存网页视觉基线并比较改版

`visual-baseline` 会保存网页的桌面和手机截图；页面改版后，用 `visual-compare` 生成离线报告。报告包含前后截图滑动对比、差异高亮、变化像素比例和图片尺寸变化提示，PNG 原图也保存在报告目录中。

首次使用时，在仓库根目录安装项目依赖和 Playwright Chromium：

```sh
uv sync
uv run playwright install chromium
```

以下示例使用仓库自带的两个静态页面，不访问外部站点。在第一个终端启动本地站点，并保持运行：

```sh
uv run python -m http.server 8765 --bind 127.0.0.1 --directory examples/visual_compare
```

在第二个终端切换到同一仓库根目录，保存基线、比较改版并打开报告：

```sh
BASELINE=results/site-baseline
REPORT=results/site-after-redesign

uv run browser-pilot visual-baseline http://127.0.0.1:8765/ --out "$BASELINE"
uv run browser-pilot visual-compare "$BASELINE" \
  --url http://127.0.0.1:8765/v2.html --out "$REPORT" --launch
```

`--launch` 会在默认浏览器中打开 `$REPORT/report.html`。报告也可稍后手动打开：

```sh
uv run python -c \
  'from pathlib import Path; import sys, webbrowser; webbrowser.open(Path(sys.argv[1]).resolve().as_uri())' \
  "$REPORT/report.html"
```

默认截取整页，视口为桌面 `1440x900`、手机 `390x844`；在基线命令中使用 `--desktop 1280x800`、`--mobile 430x932` 修改尺寸，或用 `--first-screen` 只截首屏。已有基线不会被覆盖；确认要重新采集时，才在基线命令中添加 `--update`。比较沿用基线的视口和截图方式，不修改原基线。

命令等待页面触发 `load` 后截图，并在截图时禁用动画；不会自动滚动触发懒加载，也不会等待指定元素或异步业务数据就绪。`--timeout`（默认 `30000` 毫秒）设置页面加载和截图时限，不是额外等待时间。时间戳、随机推荐和异步内容仍可能造成差异，采集前应尽量固定测试数据和页面状态。

比较按原始像素进行，不会缩放或拉伸 PNG。尺寸不同时，两张图按左上角对齐，在足以容纳两图的画布上标出新增或缺失区域；报告预览可能按比例缩小以适应窗口，可点击“查看原图”检查原始 PNG。变化像素比例仅表示像素差异，不代表变化的语义或严重程度。

比较自己的网页时，将本地网址替换为有权访问的地址。若改版前后使用同一普通 HTTP(S) 网址，且不含用户名、密码、查询参数或片段，可省略比较命令的 `--url`；否则需显式提供完整网址，因为这些部分不会保存到基线中。

需要登录时，先在相同的持久化 Chromium 配置中完成登录，再在基线采集和比较时使用同一个 `--profile`；也可设置 `BROWSER_PILOT_PROFILE`。例如，可先用 `bookmark save --url https://example.com/account --profile ./browser-profile` 打开浏览器，登录后回到终端按 Enter 保存，这也会收藏当前页面。`--headed` 只显示采集窗口，不会暂停等待手动登录。

```sh
uv run browser-pilot visual-baseline https://example.com/account \
  --profile ./browser-profile --headed --out results/account-baseline
uv run browser-pilot visual-compare results/account-baseline \
  --profile ./browser-profile --out results/account-report --launch
```

截图和报告保存在本机，Browser Pilot 不会上传这些文件；采集网页时仍会正常访问目标网站及其资源。保存的网址会移除用户名、密码、查询参数和片段，非 HTTP(S) 网址会隐藏，但网址路径、页面标题和截图仍可能包含账号、个人或业务信息，分享前请检查并遮盖敏感内容。报告不依赖在线资源，可断网查看；分享时请复制整个报告目录，保留 `report.html` 和相邻的 `images/`。

安装完成后，也可运行真实 Chromium 本地烟测。`--out` 需指定不存在或为空的目录；再次运行时请换一个目录：

```sh
uv run python scripts/smoke_page_visual_compare.py --out results/page-visual-compare-smoke
```

脚本使用当前已安装的项目环境，不安装依赖或浏览器，也不访问外部站点。它会自动启动本地页面，保存桌面和手机基线，分别验证未改动和已改动页面的报告，并检查比较过程未修改基线。输出目录保留 `baseline/`、`unchanged/report.html`、`changed/report.html` 和 `commands.log`；省略 `--out` 时，会在 `$TMPDIR` 或系统临时目录下创建并保留唯一目录，结束时打印路径。双版本静态演示的更多说明见 [`examples/visual_compare/README.md`](examples/visual_compare/README.md)。

## 保存离线阅读包

`read-pack` 只采集明确提供的文章地址，不会继续发现或遍历站点中的其他链接。可以在命令行直接列出多篇文章：

```sh
uv run browser-pilot read-pack \
  https://example.com/article-one https://example.com/article-two \
  --out results/reading-pack
```

也可以将每个网址单独放在 UTF-8 文本文件的一行中：

```text
https://example.com/article-one
https://example.com/article-two
```

```sh
uv run browser-pilot read-pack --urls-file articles.txt --out results/reading-pack
```

命令会自动识别文章正文。若页面结构需要明确指定正文，可传入 CSS 选择器，例如 `--selector "article.story"`。采集结果包含离线目录 `index.html`、各文章页面 `articles/`、本地图片 `images/` 和可用于笔记的 Markdown 文件 `markdown/`。目录与文章会保留标题、原网址和采集时间，文章中的图片引用改为本地资源路径，失败的网址会在结果中列出。

命令沿用 Browser Pilot 的持久化 Chromium 配置。需要登录的页面可先使用 `--headed` 打开浏览器完成登录，随后通过 `--profile` 指定同一配置目录；也可设置 `BROWSER_PILOT_PROFILE` 供相关浏览器命令共用。只采集自己有权访问的内容，并遵守网站的使用条款、版权和访问限制。`read-pack` 不会绕过登录、付费墙或其他访问控制。

可在本机启动仓库附带的原创文章站，查看两篇含导航和延迟加载配图的示例文章：

```sh
python3 -m http.server 8765 --directory examples/reading_pack
```

在另一个终端采集示例文章：

```sh
uv run browser-pilot read-pack \
  http://127.0.0.1:8765/articles/quiet-garden.html \
  http://127.0.0.1:8765/articles/field-notes.html \
  --selector "article.post" --out results/reading-pack
```

`uv run python scripts/smoke_reading_pack.py` 会启动示例站、运行命令行采集，并在关闭站点和阻止网络访问后用 Chromium 检查正文、Markdown 与本地图片。

```sh
uv run browser-pilot read-pack https://example.com/article \
  --selector "main article" --profile ./browser-profile --headed \
  --out results/reading-pack
```

## 导出网页表格为 CSV

首次使用前，请按[安装与快速运行](#安装与快速运行)准备 Python 环境；若尚未安装 Playwright Chromium，在仓库根目录运行：

```sh
uv sync --python 3.12
uv run playwright install chromium
```

也可以在 `$TMPDIR` 中准备独立环境和缓存，再运行下面的完整真实浏览器烟测。烟测会启动本地三页动态表格站点，通过已安装的 `browser-pilot table-export` 命令实际点击翻页，并保存命令、标准输出、CSV、摘要和 Chromium 截图；已有 Chromium 可复用，无需重复安装：

```sh
export TMPDIR="${TMPDIR:-/tmp}"
export UV_PROJECT_ENVIRONMENT="$TMPDIR/venv"
export UV_CACHE_DIR="$TMPDIR/uv-cache"
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$HOME/.cache/ms-playwright}"
uv sync --extra dev
source "$UV_PROJECT_ENVIRONMENT/bin/activate"
python3 scripts/smoke_paginated_table_csv.py
```

若 Chromium 尚未准备，可在环境同步后运行 `uv run playwright install chromium`。烟测结束时会打印独立复核产物目录，包含完整三页导出、限定两页、末页禁用、翻页未更新和原有单页导出的实际结果。

异步动态表示例另有真实浏览器烟测入口：

```sh
uv run python scripts/smoke_browser_table_csv.py
```

脚本会自动启动本地示例站，在 Chromium 中等待动态表格渲染并截取第一页，再用正式 CLI 列出两张可见表格并分别导出当前页。脚本会核对两份 CSV 的内容、来源页、行数和停止原因。运行后会打印临时产物目录，其中保存了第一页截图、两份 CSV 及采集摘要、CLI 日志和服务日志。

`table-export` 只读取页面中已加载、可见且呈现为 HTML `<table>` 的内容；不会导出普通文本表格或尚未渲染到页面中的数据。省略 `--table-selector` 后，命令会列出页面中可见的 HTML 表格及其编号；输入编号后查看预览，再按 Enter 确认导出，输入 `n` 可取消。默认只导出当前页面已加载的数据，不会滚动寻找更多行或自动翻页。

只在你有权访问的网页上使用，并遵守网站条款与访问限制。需要登录时，请先自行登录；`table-export` 不会绕过登录、验证码、付费墙或其他访问控制。命令通过本机 Chromium 复用会话，不会上传会话状态文件；仍请像保管凭据一样保护浏览器配置目录和会话文件。

省略 `--table-selector` 时，下面的命令会显示表格列表，供你查看并选择：

```sh
uv run browser-pilot table-export https://example.com/orders \
  --out results/orders.csv
```

已知要导出的表格编号时，可用 `--table-index`（编号从 1 开始）直接选择；仍会先显示预览，按 Enter 后才写入文件：

```sh
uv run browser-pilot table-export https://example.com/orders \
  --table-index 2 --out results/orders.csv
```

如果网页需要登录，请先在已登录且开放 CDP 远程调试端口（例如 `9222`）的 Chromium 中打开目标页面，再连接该浏览器；省略网页地址时会从当前页面开始，并列出可选表格：

```sh
uv run browser-pilot table-export \
  --cdp-url http://127.0.0.1:9222 \
  --out results/orders.csv
```

也可以用 `--table-selector`（兼容别名 `--selector`）传 CSS 选择器指定唯一表格。没有提供选择器时，命令会自动发现当前页面中的可见 HTML 表格，等待页面脚本完成短暂的延迟渲染，然后按页面顺序列出表格编号、标题、行数和表头。自动发现适用于已渲染为 HTML `<table>` 的动态表格，例如脚本异步填充行的表格。

`--table-index` 与 `--table-selector` 不能同时使用。省略 `--next-selector` 时只导出当前页；若设置 `--max-pages` 大于 `1`，必须同时提供 `--next-selector`。命令只会点击该选择器匹配且明确标注为下一页的链接或按钮，`--max-pages` 限制采集页数并包含起始页。达到页数上限时会提示仍可能有后续页面；未配置下一页选择器时会说明仅采集当前页。命令不会遍历其他链接或触发表单提交。

选定表格后，命令会显示表头及最多五条示例记录，按 Enter 确认导出。对于 `rowspan` 和 `colspan` 合并单元格，导出时会按 HTML 网格展开，并将单元格内容填入其覆盖的每个行列位置，因此 CSV 中相应内容会重复，不会保留视觉上的合并样式。

CSV 第一行是表格表头，保留列顺序；多行表头按列合并为一个名称，重复或缺失的列名会加序号或使用“第 N 列”。CSV 末尾会追加“来源页”列（若表格已有同名列，则使用不冲突的名称）。中文和空单元格会保留，逗号、双引号与单元格内换行会按 CSV 规则正确转义。文件使用 UTF-8 编码且不含 BOM；多数电子表格可读取 UTF-8，若直接打开时中文乱码，可通过 Excel/WPS 的文本或 CSV 导入功能并指定 UTF-8。输出路径须使用 `.csv` 扩展名。CSV 和同名 `.summary.md` 仅写入本地，摘要记录采集页数、行数、每页来源网址及停止原因。

如需直接从网页打开并按选择器选表：

```sh
uv run browser-pilot table-export https://example.com/orders \
  --table-selector "table.orders" --out orders.csv
```

页面包含多个可见表格时，也可以按自动发现列表中的编号选择，例如选择第二个表格（该命令会在预览后等待确认）：

```sh
uv run browser-pilot table-export https://example.com/orders \
  --table-index 2 --out orders.csv
```

若要翻页，可再指定下一页控件和最大页数：

```sh
uv run browser-pilot table-export https://example.com/orders \
  --table-selector "table.orders" --next-selector "button.next" \
  --max-pages 3 --out orders.csv
```

登录页面可使用已登录的当前 Chromium 会话与 `--cdp-url`；也可复用 Browser Pilot 的持久化会话，通过 `--profile` 指定配置目录或设置 `BROWSER_PILOT_PROFILE`。

本地示例站的完整运行步骤见 [`examples/table_export/README.md`](examples/table_export/README.md)。先查看真实 CLI 参数：

```sh
uv run browser-pilot table-export --help
```

在仓库根目录的一个终端启动示例站并保持运行。

```sh
python3 examples/table_export/server.py
```

在浏览器打开 `http://127.0.0.1:8765/dynamic.html`，等待页面显示概览表和动态商品表。在仓库根目录的另一个终端运行下面的命令，CLI 会列出两张可见表格。输入 `2` 并按 Enter 查看动态商品表的预览，再按 Enter 将第一页可见的两条记录导出到本地。

```sh
uv run browser-pilot table-export http://127.0.0.1:8765/dynamic.html \
  --out results/table-export/dynamic-orders.csv
```

也可以通过 `--table-index 2` 直接指定动态商品表，查看预览后按 Enter 导出。两条命令都使用默认的单页采集。

```sh
uv run browser-pilot table-export http://127.0.0.1:8765/dynamic.html \
  --table-index 2 --out results/table-export/dynamic-orders-by-index.csv
```

同一站点的本地双表示例为 `http://127.0.0.1:8765/page-choice.html`：第一张是仓库概览，第二张是订单明细，包含多行合并表头、中文、逗号和单元格内换行。在另一个终端运行下面的正式 CLI 命令会列出两张可见表格；输入 `2` 后按 Enter 查看第二张表预览，再按 Enter 导出：

```sh
uv run browser-pilot table-export http://127.0.0.1:8765/page-choice.html \
  --out results/table-export/selected-orders.csv
```

也可以直接按编号选择第二张表，查看预览并按 Enter 确认；此命令仅导出当前页的两条订单，不会自动点击“下一页”：

```sh
uv run browser-pilot table-export http://127.0.0.1:8765/page-choice.html \
  --table-index 2 --out results/table-export/second-table.csv
```

如需演练三页采集，在另一个终端运行：

```sh
uv run browser-pilot table-export http://127.0.0.1:8765/page-1.html \
  --table-selector "#orders" --next-selector "#next-page" \
  --max-pages 10 --out orders.csv
```

确认表格预览后按 Enter 开始采集。正常结果为 7 条记录；`orders.csv` 保存表头、表格内容和每行来源页，`orders.summary.md` 记录每页行数与停止原因。按 `Ctrl+C` 停止示例站。

默认最多采集一页。`--headed` 只显示本次导出启动的 Chromium 窗口，不会在导航后暂停等待手工登录。需要登录时，优先按上文通过 `--cdp-url` 连接已登录的 Chromium；也可以先在可手动操作的命令中完成登录并保存 Browser Pilot 的持久化配置，再为 `table-export` 指定相同的 `--profile`，或设置 `BROWSER_PILOT_PROFILE` 环境变量。

较轻量的原有自动烟测仍可通过已安装的 `browser-pilot table-export` 命令入口，以真实 Chromium 检查三页导出和停止条件：

```sh
uv run python scripts/smoke_table_export.py
```

烟测会验证预览、CSV 表头与特殊字符、三页导出、单页上限、末页禁用控件、重复页保护、异步加载，以及不会误点表单提交按钮。

也可以直接运行单页自动发现烟测，脚本会启动本地页面和真实 Chromium，验证两张表的发现、编号选择、延迟填充的动态表格导出、独立读取 CSV，以及无表页面的中文提示和不生成文件：

```sh
uv run python scripts/smoke_page_table_csv_export.py
```

## 录制并重放网页操作

`recipe record` 会启动真实 Chromium 会话，并在网页右上角显示步骤编辑器。照常浏览网页时，Browser Pilot 会将导航、点击、文本输入和下拉选择记录为可读步骤；快捷键 `Ctrl+Alt+Shift+S` 添加截图，`Ctrl+Alt+Shift+W` 添加等待，`Ctrl+Alt+Shift+A` 添加验证，`Ctrl+Alt+Shift+E` 提取悬停或聚焦元素的文本。可以在面板中修改每步 JSON、选择器和值或删除步骤，再保存为命名配方。配方也可在命令行查看和编辑。填表值保存在 `fill` 或 `select` 步骤的 `value` 字段中，可将固定值改成 `{{param:变量名}}`，之后用 `--param` 传入本次运行的值。关闭浏览器或在终端按 `Ctrl+C` 会自动保存当前步骤。

先启动仓库附带的本地表单站点：

```sh
python3 examples/recorder/server.py
```

在另一个终端开始录制。`--profile` 指定的目录会同时保存登录会话和命名配方；省略时可设置 `BROWSER_PILOT_PROFILE`：

```sh
uv run browser-pilot recipe record 表单申请 http://127.0.0.1:8765/ \
  --profile ./browser-profile
```

在表单中填写姓名、邮箱、类别和详情并提交。步骤面板会显示录制结果；点“停止录制”后确认并编辑步骤，再点“保存配方”。随后可在终端查看和编辑：

```sh
uv run browser-pilot recipe list --profile ./browser-profile
uv run browser-pilot recipe show 表单申请 --profile ./browser-profile

# 修改第 2 步的选择器和值，步骤编号从 1 开始。
uv run browser-pilot recipe edit 表单申请 \
  --set '2.selector=input[name="name"]' \
  --set '2.value=林青' \
  --profile ./browser-profile
```

### 导出独立 Playwright 脚本

`recipe script` 根据已保存配方生成 Python 脚本。省略 `--out` 时，脚本内容输出到终端供检查；指定路径时会保存为文件。导出的脚本使用配方中保存的步骤、选择器和值，可用 Python 直接运行：

```sh
# 预览脚本
uv run browser-pilot recipe script 表单申请 --profile ./browser-profile

# 导出并运行脚本
uv run browser-pilot recipe script 表单申请 \
  --profile ./browser-profile --out 表单申请.py
uv run python 表单申请.py
```

脚本会在当前目录的 `results/` 中保存截图和提取结果，并在终端逐步显示执行状态。需要修改运行步骤时，先用 `recipe edit` 更新配方，再重新导出。下面展示另一种方式：直接通过命名配方重放，并用 `--param` 覆盖输入值。

```sh
# 用新值重放任务；--param 可重复指定，--url 可覆盖起始网址。
DEMO_EMAIL="$(printf '%s@%s' demo example.test)"
uv run browser-pilot recipe run 表单申请 \
  --url http://127.0.0.1:8765/ \
  --param 姓名="林青" \
  --param "邮箱=${DEMO_EMAIL}" \
  --param 类别=research \
  --param 详情="由录制任务重新提交的申请。" \
  --profile ./browser-profile --out examples/recorder/results
```

成功运行后，终端会打印 `运行记录 ID：...`。复制该 ID 可从**本次运行记录**导出脚本；这与上面的 `recipe script` 不同，后者按当前保存的配方导出。运行记录导出的脚本会保留本次实际使用的参数和 `--url` 起始网址覆盖：

```sh
RUN_ID="从 recipe run 输出复制的运行记录 ID"
uv run browser-pilot recipe history script "$RUN_ID" \
  --profile ./browser-profile --out 表单申请-本次运行.py
uv run python 表单申请-本次运行.py
```

导出脚本可能包含本次运行填写的姓名、邮箱或其他敏感值；请妥善保存在本地，避免提交到代码仓库或分享给他人。重放时终端会逐步显示执行结果，`results/report.md` 保存运行报告；示例站将实际收到的字段写入 `results/recorder-fixture/submission.json`。运行完成后可用 `uv run browser-pilot recipe delete 表单申请 --profile ./browser-profile` 删除配方。录制、编辑、导出脚本和重放的完整本地表单示例见 [`examples/recipe_recorder/README.md`](examples/recipe_recorder/README.md)。

以下精简端到端烟测通过真实 CLI 和 Chromium 录制“打开首页、跳转表单、填写并提交”，再立即运行已保存任务并核对服务端收到的字段：

```sh
uv run python scripts/smoke_action_recorder.py
```

可另行运行命名配方重放烟测，使用真实 CLI 和 Chromium 执行多步骤表单配方，并核对服务端收到的字段、提取结果 JSON 与 CSV、截图 PNG 及运行报告。烟测在临时目录中生成配方和结果，结束后自动清理：

```sh
uv run python scripts/smoke_recipe_replay.py
```

多步骤项目申请配方的依赖安装、参数、手动回放和产物查看方式见 [`examples/recipe_replay/README.md`](examples/recipe_replay/README.md)。

## 配方与其他命令

### 直接编写和重放 YAML 配方

YAML 配方包含 `steps` 列表，每个步骤只配置一个操作。`navigate` 可以使用 `{{url}}` 接收运行时网址，填写值可以使用 `{{param:名称}}` 接收运行时参数：

```yaml
name: contact-form
format: both
steps:
  - navigate:
      url: "{{url}}"
  - fill:
      selector: "input[name='email']"
      value: "{{param:email}}"
  - click:
      selector: "button[type='submit']"
  - wait-for:
      selector: "#confirmation"
  - extract:
      name: confirmation
      selector: "#confirmation"
      fields:
        message: text
```

可以用命令行参数创建配方。`--fill`、`--click`、`--wait-for` 和 `--extract` 可以重复指定，生成的配方默认保存到配置目录，也可以用 `--out` 写出 YAML 文件：

```sh
uv run browser-pilot recipe create product-search \
  --url https://example.test/ \
  --click "#open-search" \
  --fill "input[name='q']={{param:query}}" \
  --wait-for "#search-results" \
  --extract "#search-results" \
  --format both \
  --profile ./browser-profile
```

将上面的 YAML 示例保存为 `contact-form.yaml` 后，可以导入为命名配方：

```sh
uv run browser-pilot recipe create --file contact-form.yaml \
  --name contact-form --profile ./browser-profile
```

在运行前校验 YAML 文件或配置目录中的命名配方：

```sh
uv run browser-pilot recipe validate product-search --profile ./browser-profile
uv run browser-pilot recipe validate contact-form --profile ./browser-profile
```

重放时，`--url` 覆盖配方的首次导航地址，`--param` 按 `键=值` 替换配方中的 `{{param:键}}`，可以重复指定：

```sh
uv run browser-pilot recipe replay product-search \
  --url https://example.test/ \
  --param "query=blue notebook" \
  --out results/product-search \
  --profile ./browser-profile
```

如需审阅整次配方执行前后的页面状态，可为 `run`、`recipe run` 或 `recipe replay` 指定 `--page-change-report-dir`。目录会保存 `report.md`、`report.json`、`before.png` 和 `after.png`，CLI 会显示产物的绝对路径。报告包含前后页面网址、标题与可见文本摘要，不逐步记录操作。

执行前状态在第一步操作前采集；新建页面首次导航前为 `about:blank`，空白截图、空标题和空文本属于正常基线，并非采集失败。报告请使用 `--out` 的独立子目录或另一个目录，避免与运行报告重名：

```sh
uv run browser-pilot run recipes/account.yml \
  --out results/account \
  --page-change-report-dir results/account/page-changes

uv run browser-pilot recipe replay product-search \
  --url https://example.test/ \
  --param "query=blue notebook" \
  --out results/product-search \
  --page-change-report-dir results/product-search/page-changes \
  --profile ./browser-profile
```

截图和文本摘要可能包含登录信息、表单内容等敏感数据，分享前请检查并遮盖，不要提交到版本库。页面变化报告烟测见下方验证清单。

`recipe replay --export` 用于配方中恰有一个 `extract-table` 步骤的情况。导出路径必须以 `.csv` 或 `.json` 结尾，`--out` 指定运行报告、截图和其他产物目录：

```sh
uv run browser-pilot recipe replay recipes/products.yaml \
  --url https://example.test/products \
  --export results/products.csv \
  --out results/products-run
```

执行失败时，终端会显示配方名称、步骤序号、操作目标、原始错误，以及本地现场报告和截图路径。程序不会自动重放已完成的步骤；修正后手动重新运行前，请先确认先前的点击或提交是否已生效，避免重复提交。

可从仓库根目录运行下面的离线示例，观察过期断言如何失败，再重放修正版。页面使用本地 `file://` 地址，无需启动 HTTP 服务：

```sh
PAGE="file://$(pwd)/examples/recipe-failure/index.html"
OUT="${TMPDIR:-/tmp}/browser-pilot-recipe-failure"

if uv run browser-pilot recipe replay examples/recipe-failure/outdated.yaml \
  --url "$PAGE" --out "$OUT/outdated"; then
  echo "预期过期配方失败，但它运行成功了。" >&2
  exit 1
else
  status=$?
  if [ "$status" -ne 2 ]; then
    echo "过期配方以意外状态码 $status 退出。" >&2
    exit "$status"
  fi
fi
```

过期配方预期以状态码 `2` 失败。打开 `$OUT/outdated/failure.report.md` 查看失败步骤和已完成步骤；本例应在第 2 步（断言）因按钮文案已更新而失败。报告链接到 `$OUT/outdated/failure.png`，可查看失败时的页面状态。截图保存在本机，可能包含个人信息、登录后页面内容或表单数据；分享或提交前请先检查，必要时遮盖敏感信息。确认失败原因后，校验并重放修正版：

```sh
uv run browser-pilot recipe validate examples/recipe-failure/corrected.yaml
uv run browser-pilot recipe replay examples/recipe-failure/corrected.yaml \
  --url "$PAGE" --out "$OUT/corrected"
```

修正版预期以状态码 `0` 完成，成功报告位于 `$OUT/corrected/report.md`。以上命令均从仓库根目录运行，产物保存在 `${TMPDIR:-/tmp}/browser-pilot-recipe-failure`。

也可以运行自动检查，让程序启动本地示例站点，并通过真实 Chromium 验证失败现场和修正后的页面结果：

```sh
uv run python scripts/smoke_recipe_failure_scene.py
```

检查产物保存在临时目录，退出后会自动清理；手动运行上面的命令则保留产物，方便查看报告和截图。

### 查看最近运行记录

配方运行会在 `--out` 目录保存主记录 `${OUT}/runs/<运行记录ID>/run.json`；指定 `--profile` 时，还会在该浏览器配置目录的 `run_history/<运行记录ID>/run.json` 保存一份可查询的历史记录。成功产物通常包括 `report.md`、提取结果和截图；失败产物包括 `failure.report.md` 与 `failure.png`。

为便于查询，可在回放时显式使用同一个浏览器配置目录：

```sh
export BROWSER_PILOT_PROFILE="./browser-profile"
uv run browser-pilot recipe history list --profile "$BROWSER_PILOT_PROFILE"
uv run browser-pilot recipe history show <运行记录ID> --profile "$BROWSER_PILOT_PROFILE"
uv run browser-pilot recipe history show <运行记录ID> --json --profile "$BROWSER_PILOT_PROFILE"
uv run browser-pilot recipe history open <运行记录ID> --profile "$BROWSER_PILOT_PROFILE"
```

`history list` 按开始时间倒序列出记录；`show` 查看步骤、状态和产物，`open` 优先打开 `run.html`、`run.md`、`report.html` 或 `report.md`，没有这些文件时回退到 `run.json`。回放命令也应传入 `--profile "$BROWSER_PILOT_PROFILE"`，或使用同名的 `BROWSER_PILOT_PROFILE` 环境变量，以便记录写入预期的配置目录。

#### 运行本地表单配方示例

下面的示例通过 `file://` 直接打开本地页面，提交逻辑也在页面内完成，无需启动 HTTP 服务。先安装项目依赖，并确认环境已有可由 Playwright 启动的 Chromium。

```sh
export UV_PROJECT_ENVIRONMENT="${TMPDIR:-/tmp}/venv"
uv sync --extra dev

PROFILE="${TMPDIR:-/tmp}/browser-pilot-recipe-run-profile"
OUT="${TMPDIR:-/tmp}/browser-pilot-recipe-run-output"
uv run browser-pilot recipe validate examples/recipe_run_artifacts/request.yaml
uv run browser-pilot recipe replay examples/recipe_run_artifacts/request.yaml \
  --url "file://$(pwd)/examples/recipe_run_artifacts/request.html" \
  --profile "$PROFILE" --out "$OUT"
```

成功回放会在 `$OUT` 下生成 `report.md`、`confirmation.json`、`confirmation.csv`、`request-ready.png` 和 `request-submitted.png`。终端会显示运行记录 ID。先查看最近记录，再复制 ID 传给 `show` 或 `open`。

```sh
uv run browser-pilot recipe history list --profile "$PROFILE"
uv run browser-pilot recipe history show <运行记录ID> --profile "$PROFILE"
uv run browser-pilot recipe history show <运行记录ID> --json --profile "$PROFILE"
uv run browser-pilot recipe history open <运行记录ID> --profile "$PROFILE"
```

使用 `edit` 从网页表格创建可重复运行的 YAML 配方：

```sh
uv run browser-pilot edit https://example.com/products --out products.yaml
uv run browser-pilot extract products.yaml --out results/products.csv
```

`extract` 接收 YAML 配方路径或内置配方名称，必需的 `--out` 指定 CSV 或 JSON **结果文件路径**，扩展名须为 `.csv` 或 `.json`。配方须包含且仅包含一个 `extract-table` 步骤，并配置 `selector` 和非空 `columns` 映射，可通过 `row_selector` 指定数据行。配方还可包含 `extract` 字段提取、导航、等待、点击、填写和截图步骤，`--out` 导出其中的表格提取结果，并在同一目录生成同名 `.png` 截图和 `.report.md` 报告。仓库中的 `examples/table_recipe.yaml` 展示了分页、懒加载和 CSV/JSON 输出。

例如，内置的 [`extract-article`](recipes/extract-article.yaml) 会从包含 `#article-record` 表格的页面读取标题、正文及来源链接，`--url` 可覆盖配方的首次导航网址。可直接复制[在独立目录首次运行已安装包](#在独立目录首次运行已安装包)中的完整本地示例，无需寻找符合结构的公网文章。

需要查看浏览器执行过程时添加 `--headed`。需要登录的页面可使用 `--session 名称`，或用 `--storage-state state.json` 加载 Playwright 状态文件；两者不能同时指定。`--profile` 指定已保存会话所在的配置目录，也可通过 `BROWSER_PILOT_PROFILE` 环境变量设置。

也可用一条命令启动本地 HTTP 样例站，通过真实 Chromium 执行正式 `extract` 命令，并核对结果中的标题、正文和来源网址与页面内容一致：

```sh
bash scripts/smoke_extract_recovery.sh
```

该脚本会运行 `uv sync --extra dev`，并将 uv 缓存、虚拟环境和临时文件放入 `$TMPDIR`；它复用环境中已预置的 Playwright Chromium，不负责准备浏览器运行时。每次默认在 `${TMPDIR:-/tmp}/browser-pilot-extract-recovery-output.*` 下创建独立目录写入 JSON 结果，也可通过 `SMOKE_EXTRACT_RECOVERY_OUT_DIR` 指定固定输出目录。

2026-12-16 本地实测运行上述命令成功（退出码 `0`），真实 Chromium 从临时文章页提取到标题、正文和来源网址。该次运行分配到端口 `46599`；端口每次运行动态变化，`extracted.json` 内容如下：

```json
[
  {
    "title": "CI 恢复烟测：本地文章标题",
    "body": "用于验证 browser-pilot extract 的恢复正文；这段中文内容必须完整保存。",
    "source_url": "http://127.0.0.1:46599/article?recovery=1"
  }
]
```

CI 提取恢复烟测可单独运行。脚本会启动本地网页，表格先呈现一行，再由滚动事件延迟加载两行；Playwright 还会检查页面标题、链接、控制台错误、脚本异常及 HTTP 5xx。真实 CLI 分别执行配方回放与 `extract`，并核对三行数据中的标题、正文和来源网址，同时确认两种运行方式导出的结果一致。运行前请先安装项目依赖并准备可用的 Chromium。

```sh
uv run --no-sync python scripts/smoke_extract_ci_recovery.py
```

### CI 故障审计与恢复记录

本地审计基线为提交 `651898120cd5adf8066d1df92f0d97cc5038a278`（2026-12-16）。此前基线 `dfe4f23902b5b28ff7d29765d10d14c4fb5eb17e`（2026-12-15）对应的 CI Run `49540380873`（#145）整体成功；这不能反推其他提交上失败的具体原因。

历史失败记录包括 Run `49380757253`（SHA `eecde1d3f4b809d6400d0e94f263927151229dd4`，job `151978462704`）、Run `49367899883`（SHA `2016384f682b7179d25afe24941eccdc149d2e17`，job `151932497432`）和 Run `49354971087`（SHA `efac1fa3ef334a3545f600b8df350d101661dc0c`，job `151886171553`）。公开页面只显示 `Test recipes and browser-pilot extract smoke` 步骤退出码为 1，以及之后的 checkout 清理阶段出现 git exit 128；页面要求登录查看详细日志，日志 API 返回 HTTP 403（`Must have admin rights to Repository.`）。因此无法确认失败的内层命令，也无法将根因归类为 Chromium 依赖、配方解析、提取内容或 CLI 输出问题；清理告警本身也不能证明是主步骤失败原因。

失败运行使用的原始命令块由 `.github/workflows/ci.yml` 中同名步骤定义，其中包含 `uv sync --extra dev`、浏览器准备、各配方与浏览器烟测、`uv run browser-pilot extract examples/table_recipe.yaml --out "${TMPDIR:-/tmp}/products.csv"` 及 CSV/PNG 非空断言。该步骤单独执行的恢复验收命令为 `uv run python scripts/smoke_extract_ci_recovery.py`。此脚本启动本地 HTTP 样例站，通过真实 Chromium 和正式 CLI 分别运行配方回放与 `extract`，逐项比较标题、正文、来源网址及两种导出结果；懒加载等待值使用产品默认值 200 毫秒，避免测试以零等待覆盖正常配置。

本地审计运行记录和可复跑命令见 [`docs/validation/extract-ci-recovery-2026-12-16.md`](docs/validation/extract-ci-recovery-2026-12-16.md)。本地成功只证明该次复现通过，不代替最终提交 SHA 的远端 CI 检查。

使用 `form-fill` 根据 JSON 或 CSV 填写表单，默认保留页面供人工检查：

```sh
uv run browser-pilot form-fill https://example.com/request \
  --data request.json --out results --headed
```

### 按 CSV 批量填写网页表单

`form-fill-batch` 按 CSV 的每行数据依次填写并提交你有权访问和提交的网页表单。映射 JSON 将 CSV 列名对应到网页字段的可见标签、`name`、`id`、CSS 选择器或发现字段时生成的 `key`。例如，`姓名` 列可映射到网页表单中的 `full_name`：

```json
{
  "姓名": "full_name",
  "邮箱": "email",
  "需求": "details"
}
```

省略映射时会按 CSV 列名匹配网页字段。下拉框和单选框的值可使用页面选项值或可见文字。默认只读取 CSV 并显示逐行预览，不会启动浏览器或提交。检查预览后添加 `--execute`，才会使用现有的持久化 Playwright 会话执行提交：

```sh
uv run browser-pilot form-fill-batch https://example.com/request \
  --csv requests.csv --mapping field-mapping.json --out results

uv run browser-pilot form-fill-batch https://example.com/request \
  --csv requests.csv --mapping field-mapping.json --out results --execute
```

执行后，终端逐行显示提交状态和网页反馈，`results/form-fill-report.json` 保存每行状态、CSV 值、字段匹配及反馈或错误，便于筛选失败记录后单独补交。只要有一行失败，命令就以非零状态退出。运行需要登录的页面时，通过相同的持久化配置目录复用已登录的 Chromium 会话；`--headed` 可显示浏览器窗口，`--profile` 可指定配置目录，省略时沿用 `BROWSER_PILOT_PROFILE`：

```sh
uv run browser-pilot form-fill-batch https://example.com/request \
  --csv requests.csv --mapping field-mapping.json --execute \
  --profile ./browser-profile --headed --out results
```

仓库附带原创本地表单和 CSV，可先预览三条映射记录，再用真实 CLI 逐条提交并核对行级报告。先在一个终端启动示例站：

```sh
python3 examples/form_fill/server.py
```

在另一个终端为示例登录状态准备持久化浏览器配置。`/session/start` 会设置本地示例 Cookie 并跳转到表单；后续执行使用同一个配置目录。这里用 `inspect-form` 打开登录入口并列出网页字段，生成的 JSON 可作为单条表单填写值模板；批量字段对应关系由后续命令的 `--mapping` 文件提供：

```sh
form_profile="results/form-fill-profile"
uv run browser-pilot inspect-form http://127.0.0.1:8765/session/start \
  --output results/form-fields.json --profile "$form_profile"
```

先运行预览命令。它只读取 CSV 并显示列映射和逐行填写值，不会打开浏览器、建立会话或提交数据：

```sh
uv run browser-pilot form-fill-batch http://127.0.0.1:8765/ \
  --csv examples/form_fill/sample.csv \
  --mapping examples/form_fill/mapping.json \
  --profile "$form_profile" --out results/form-fill
```

核对预览后，添加 `--execute` 才会调用 Chromium 提交每行数据：

```sh
uv run browser-pilot form-fill-batch http://127.0.0.1:8765/ \
  --csv examples/form_fill/sample.csv \
  --mapping examples/form_fill/mapping.json \
  --profile "$form_profile" --execute --out results/form-fill
```

终端会逐行显示提交状态和网页反馈；`results/form-fill/form-fill-report.json` 保存每行原始值、字段匹配、网页反馈及失败原因。失败行仍保留在报告中，可将其原始值整理到新的 CSV 后补交。示例服务端的 `/status.json` 和 `/submissions.json` 可核对实际收到的记录，完整步骤见 [`examples/form_fill/README.md`](examples/form_fill/README.md)。

`download-links` 可预览并下载页面附件。`watch` 保存页面区域的文本基线并检查后续变化。`compare-pages` 生成两张页面截图的离线对比报告。各命令的参数说明可通过 `uv run browser-pilot --help` 和 `uv run browser-pilot 命令 --help` 查看。

## 保存并复用网页填表模板

经常填写同一张申请表时，可以把团队、项目说明等常用值保存为模板，每次只改姓名和邮箱。下面按创建、列出、预览和执行的顺序演示命令。与 `form-fill-batch --execute` 不同，`form-template` **只填入，不自动提交**，批量执行时也一样。

先在仓库根目录启动本地示例网页：

```sh
python3 -m http.server 8765 --bind 127.0.0.1 --directory examples/form_map
```

### 创建模板

在另一个终端执行以下命令，后续示例沿用同一终端的变量。各子命令用相同的 `--profile` 目录复用模板和浏览器配置。

`create` 会扫描网页并保存模板。创建时可重复传入 `--set 键=值`，仅选中显式指定的字段，其余字段跳过并保留网页现有值。省略 `--set` 时保存全部可扫描字段。键可用字段标签、`name` 属性或 CSS 选择器，本例使用 `name`。

```sh
form_profile="results/form-template-profile"
form_url="http://127.0.0.1:8765/form.html"
uv run browser-pilot form-template create 项目申请 "$form_url" \
  --set "applicant=林晓雨" --set "email=lin@example.com" \
  --set "team=product" --set "notes=更新项目申请表" \
  --profile "$form_profile"
```

### 列出和维护模板

使用 `list` 列出当前配置目录中的模板，使用 `show` 查看某个模板保存的网页地址、字段和值：

```sh
uv run browser-pilot form-template list --profile "$form_profile"
uv run browser-pilot form-template show 项目申请 --profile "$form_profile"
```

在 `edit`、`preview` 和 `fill` 中，`--set` 会覆盖并启用指定字段，其余字段保留原有选择状态。`edit` 保存修改，`copy` 创建独立副本，`delete` 在这里仅删除副本。

```sh
uv run browser-pilot form-template edit 项目申请 \
  --set "notes=简化项目申请流程" --profile "$form_profile"
uv run browser-pilot form-template copy 项目申请 项目申请副本 --profile "$form_profile"
uv run browser-pilot form-template delete 项目申请副本 --profile "$form_profile"
```

### 预览模板

`preview` 对照真实网页显示字段匹配和待填值，不写入控件。可以用 `--url` 临时指定目标网址，用 `--set` 临时覆盖字段值，预览不会修改原模板。下面把申请人临时改为周明，并把预览结果保存为 JSON：

```sh
uv run browser-pilot form-template preview 项目申请 \
  --url "$form_url" --set "applicant=周明" \
  --out results/form-template-preview --profile "$form_profile"
```

### 执行填入

`fill` 才会把模板值写入网页控件，但仍不会提交表单。单条填写可以用 `--set` 临时覆盖字段；`--out` 会保存逐条截图和 JSON 报告：

```sh
uv run browser-pilot form-template fill 项目申请 \
  --url "$form_url" --set "applicant=周明" \
  --out results/project-request --profile "$form_profile"
```

使用 `fill --csv` 时，所有行复用同一浏览器上下文，每行重新打开目标页，并共用指定的配置目录。下面两条记录只覆盖姓名和邮箱，团队和项目说明仍取模板默认值。

```sh
printf '%s\n' 'applicant,email' '林晓雨,lin@example.com' '周明,zhou@example.com' \
  > results/project-requests.csv
uv run browser-pilot form-template fill 项目申请 \
  --csv results/project-requests.csv --out results/project-requests \
  --profile "$form_profile"
```

如果网页上缺少某个字段，程序会跳过该字段并继续填写其他字段。打开 `results/project-requests` 中的逐条截图和 JSON 结果，核对填入、跳过或失败的字段。省略 `--out` 时，结果保存在 `results/form-templates`。

### 一键冒烟

在依赖和 Playwright Chromium 已准备好的环境中运行以下命令。脚本会启动本地示例页面，验收模板创建、列出、预览、选定字段填入及结果报告，并确认未选字段保持原值、没有自动提交。

```sh
python scripts/smoke_form_fill_template.py
```

### 在网页中预览和填入

要边看网页边调整内容，可任选以下一个入口。`open` 直接打开模板控制页；使用交互式字段地图时，点击侧栏的“填表模板”按钮即可打开：

```sh
uv run browser-pilot form-template open "$form_url" \
  --name 项目申请 --profile "$form_profile"
```

```sh
uv run browser-pilot form-map "$form_url" --interactive \
  --profile "$form_profile"
```

1. 在独立的控制标签页选择“项目申请”，或新建模板，填写名称和字段值后保存。也可编辑、复制或删除已保存的模板。
2. 预览字段匹配和待填内容，单独修改“申请人姓名”，或跳过不想覆盖的字段。
3. 点击“全部填入”，查看各字段的执行结果。切回目标页检查内容，阅读申请须知并自行勾选确认后，才手动点击“提交演示申请”。

**隐私提示：** 模板以明文 JSON 保存在配置目录的 `form-templates` 子目录中。只在有权操作的页面上使用，不要保存密码、验证码或支付信息。命令历史、CSV、截图和结果文件也可能包含个人信息，请妥善保管。

## 用配方复用表单填写步骤

需要反复填写同类网页表单时，可在 YAML 配方中使用 `fill`。优先用唯一且稳定的可访问标签定位字段；标签不明确时可指定稳定的 CSS `selector`。仓库提供了可直接运行的中文配方 [`examples/recipe_form_fill/form_fill.yaml`](examples/recipe_form_fill/form_fill.yaml)，示例如下：

```yaml
name: project-application-fill
steps:
  - navigate:
      url: "{{url}}"
  - fill:
      label: "联系人姓名"
      value: "{{param:contact_name}}"
  - fill:
      selector: "#request-details"
      value: "{{param:request_details}}"
  - assert:
      selector: "#contact-name"
      value: "{{param:contact_name}}"
  - assert:
      selector: "#request-details"
      value: "{{param:request_details}}"
```

先在一个终端启动本地示例页面：

```sh
python3 -m http.server 8765 --bind 127.0.0.1 \
  --directory examples/recipe_form_fill
```

再在另一个终端运行配方。`--review` 会打开可见 Chromium，执行完成后等待你检查页面；可以先修改字段，再在页面中手动点击“提交演示申请”。页面会显示本地演示状态，配方本身不会自动点击提交；检查或提交后回到终端按 Enter 关闭浏览器：

```sh
uv run browser-pilot recipe replay examples/recipe_form_fill/form_fill.yaml \
  --url http://127.0.0.1:8765/form.html \
  --param "contact_name=林晓雨" \
  --param "request_details=请确认项目申请信息" \
  --review --out results/recipe-form-fill
```

`fill` 支持 `label` 或 `selector` 两种定位方式，运行时参数通过可重复使用的 `--param 名称=值` 传入。无需人工交互时可省略 `--review`，配方仍会执行填写和断言。以下端到端烟测会通过真实 CLI 启动 Chromium、打开本地页面并核对字段值，同时确认没有提交表单：

```sh
uv run python scripts/smoke_recipe_form_fill.py
```

## 上传明确指定的本地附件

配方可用 `upload` 将明确列出的文件交给页面上的文件控件。`label` 或 `selector` 必须唯一定位到 `<input type="file">`；一次指定多个文件时控件必须支持 `multiple`。文件名按配方文件所在目录解析相对路径，也可以写绝对路径；程序只检查并读取 `files` 中列出的普通文件，不搜索目录、不展开通配符。成功消息只表示浏览器已把所列文件交给控件，不代表网站已接收；如需上传给网站，配方还应执行页面提供的提交操作，并用页面断言核对结果。

下面的配方可以复制到 `examples/recipe_form_fill/upload.yaml`，在本地页面选择两个测试附件，并由页面显示所选文件名：

```yaml
name: 指定附件演练
steps:
  - navigate:
      url: "{{url}}"
  - upload:
      label: "选择一个或多个附件"
      files:
        - "synthetic-alpha.txt"
        - "synthetic-beta.bin"
  - click:
      selector: "#check-selection"
  - assert:
      selector: "#upload-status"
      text: "已选择 2 个附件"
```

若要在本地页面尝试，先在配方文件旁创建两个合成附件，再在一个终端启动静态页面：

```sh
printf 'synthetic attachment alpha\n' > examples/recipe_form_fill/synthetic-alpha.txt
printf 'synthetic attachment beta\n' > examples/recipe_form_fill/synthetic-beta.bin
python3 -m http.server 8765 --bind 127.0.0.1 \
  --directory examples/recipe_form_fill
```

将上面配方保存为 `examples/recipe_form_fill/upload.yaml`，然后在另一个终端执行：

```sh
uv run browser-pilot recipe replay examples/recipe_form_fill/upload.yaml \
  --url http://127.0.0.1:8765/upload-demo.html \
  --out results/local-file-upload
```

此页面只演练控件选择，不会发送或接收文件。正式网站的接收结果须由其页面响应或其他可信确认方式单独验证。仓库中的真实 Chromium/HTTP multipart 接收端烟测可通过 `uv run python scripts/smoke_recipe_upload_delivery.py` 重现；它只使用临时目录内生成的合成附件，并验证接收文件名、数量和字节内容。

## 开发与验证

### 快速回归

适合本地改动后的快速检查；首次运行前先完成上面的依赖安装，并确认环境已预置可用的 Chromium：

```sh
export UV_PROJECT_ENVIRONMENT="${TMPDIR:-/tmp}/venv"
uv sync --extra dev
uv run --extra dev pytest -q tests/test_form_map_smoke.py
uv run python scripts/smoke_responsive_previews.py
uv run python scripts/smoke_responsive_screenshots.py
uv run python scripts/smoke_table_export.py
uv run python scripts/smoke_recipe_replay.py
uv run python scripts/smoke_page_change_report.py
```

配方重放烟测会在临时目录验证表单提交内容，以及 `confirmation.json`、`confirmation.csv`、`application-ready.png`、`application-submitted.png` 和 `report.md`。

### 完整本地验证（Ubuntu）

下面的命令会在 Ubuntu 本地运行 GitHub Actions 中的测试和浏览器烟测步骤。先完成上面的冷机器准备，浏览器路径沿用 `PLAYWRIGHT_BROWSERS_PATH`，未设置时使用当前用户的 `$HOME/.cache/ms-playwright`。GitHub 托管 CI 会由工作流自行安装 Python、系统工具、依赖和 Chromium。

```sh
export UV_PROJECT_ENVIRONMENT="${TMPDIR:-/tmp}/venv"
export UV_CACHE_DIR="${TMPDIR:-/tmp}/uv-cache"
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$HOME/.cache/ms-playwright}"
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
uv run python scripts/smoke_page_pdf_export.py
uv run python scripts/smoke_page_snapshot.py
uv run python scripts/smoke_accessibility_report.py
uv run python scripts/smoke_annotated_capture.py
uv run python scripts/smoke_form_json_export.py
uv run pytest -q
uv run python scripts/smoke_session_bookmarks.py
uv run python scripts/smoke_page_compare.py --launch
uv run browser-pilot extract examples/table_recipe.yaml \
  --out "${TMPDIR:-/tmp}/products.csv"
test -s "${TMPDIR:-/tmp}/products.csv"
test -s "${TMPDIR:-/tmp}/products.png"
bash scripts/smoke_extract_recovery.sh
uv run python scripts/smoke_extract_ci_recovery.py
uv run python scripts/smoke_table_export.py
uv run python scripts/smoke_browser_table_csv.py
uv run python scripts/smoke_paginated_table_csv.py
uv run python scripts/smoke_page_table_csv_export.py
uv run python scripts/smoke_table_csv_export.py
uv run python scripts/smoke-form-fill.py
uv run python scripts/smoke-page-watch.py
uv run python scripts/smoke-linked-downloads.py
uv run python scripts/smoke_download_results.py
uv run python -m pytest tests/test_download_selection.py -q
uv run python scripts/smoke-download-collector.py
uv run python scripts/smoke_url_audit.py
uv run python scripts/smoke_link_audit.py
```

该清单按 `.github/workflows/ci.yml` 的执行顺序整理；冷环境已经安装过 Chromium 时，重复运行 `uv run playwright install --with-deps chromium` 只会确认浏览器可用。GitHub Actions 还会在同一顺序中运行这些测试、配方检查和真实 Chromium 烟测。
