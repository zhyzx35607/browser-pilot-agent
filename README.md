# Browser Pilot

Browser Pilot 使用 Playwright 和明确的选择器执行重复浏览器任务，支持复用本机 Chromium 登录会话。它适合采集本人有权访问的网页内容、填写表单、下载附件和检查页面变化。

## 功能亮点

- 通过 `tables` 预览网页表格，再把分页结果导出为 CSV。
- 为导出的每一行记录来源页，保留中文、多行单元格，并正确转义逗号和引号。
- 复用持久化 Chromium 会话，支持需要登录的本人授权页面。
- 将明确指定的文章地址保存为包含正文、配图和 Markdown 的离线阅读包。
- 使用 YAML 配方重复执行页面导航、表格提取和截图。
- 提供表单填写、附件下载、页面监控和截图对比命令。

## 安装与快速运行

需要 Python 3.10 或更新版本，以及 `uv`。安装依赖并下载 Chromium：

```sh
export UV_PROJECT_ENVIRONMENT="${TMPDIR:-/tmp}/venv"
uv sync --extra dev
uv run playwright install chromium
```

## 网页截图画廊

将要检查的网址逐行写入 UTF-8 文本文件，然后一次拍下桌面和手机全页截图，并生成无需联网的本地画廊：

```text
https://example.com/
https://example.com/pricing
https://example.com/contact
```

```sh
uv run browser-pilot screenshots urls.txt --out results/gallery
```

默认桌面尺寸为 1440x900，手机尺寸为 390x844。用 `--desktop 宽x高` 和 `--mobile 宽x高` 设置自定义尺寸，例如 `--desktop 1280x800 --mobile 430x932`。命令会在 `results/gallery/index.html` 生成画廊，并把 PNG 原图保存到同一目录的 `images/` 中。画廊按页面展示桌面和手机版截图、网页标题、原网址和拍摄时间，点击图片即可查看原图。打不开的网址会标出中文错误说明，不会生成截图。

要拍摄需要登录才能访问的页面，先通过带 `--headed` 的浏览器命令登录，再使用相同的 `--profile`。省略 `--profile` 时，命令会沿用 `BROWSER_PILOT_PROFILE` 设置的共享浏览器配置或默认配置：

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

`uv run python scripts/smoke_screenshot_gallery.py --launch` 可在一次运行中启动示例站、使用真实 Chromium 完成截图与画廊验收。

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

运行三页本地示例，验证真实浏览器预览和 CSV 导出：

```sh
python scripts/smoke_table_export.py
```

## 导出分页表格

指定网页地址、表格选择器、下一页按钮、页数上限和输出文件。命令会先展示表头与首行样例，确认后才开始导出：

```sh
uv run browser-pilot tables https://example.com/orders \
  --table-selector "table.orders" \
  --next-selector "button.next" \
  --pages 3 \
  --out orders.csv
```

`--pages` 包含起始页，默认只采集一页。命令遇到不可用的下一页按钮或达到页数上限时停止，并在 CSV 的“来源页”列记录每行来自哪个网址。输出文件旁会生成来源摘要，列出实际采集页数和每页行数。`tables` 的输出路径使用 `.csv` 扩展名。

在一个终端启动仓库附带的三页中文示例站：

```sh
python3 -m http.server 8765 --directory examples/table_export
```

再在另一个终端运行采集命令：

```sh
uv run browser-pilot tables http://127.0.0.1:8765/page-1.html \
  --table-selector "#orders" --next-selector "#next-page" \
  --pages 3 --out orders.csv
```

默认使用 Browser Pilot 的持久化 Chromium 配置目录。需要登录时可以先运行带 `--headed` 的命令完成登录，之后复用同一配置目录。使用 `--profile` 指定配置目录，或设置 `BROWSER_PILOT_PROFILE` 环境变量：

```sh
uv run browser-pilot tables https://example.com/orders \
  --table-selector "#orders" --pages 2 --out orders.csv \
  --headed --profile ./browser-profile
```

仍可使用原有的交互式 `table-export` 命令选择页面上的表格：

```sh
uv run browser-pilot table-export https://example.com/orders --out orders.csv
```

## 配方与其他命令

使用 `edit` 从网页表格创建可重复运行的 YAML 配方：

```sh
uv run browser-pilot edit https://example.com/products --out products.yaml
uv run browser-pilot extract products.yaml --out products.csv
```

配方支持页面导航、等待元素、点击、填写、字段提取、表格提取和截图。仓库中的 `examples/table_recipe.yaml` 展示了分页、懒加载和 CSV/JSON 输出。

使用 `form-fill` 根据 JSON 或 CSV 填写表单，默认保留页面供人工检查：

```sh
uv run browser-pilot form-fill https://example.com/request \
  --data request.json --out results --headed
```

`download-links` 可预览并下载页面附件。`watch` 保存页面区域的文本基线并检查后续变化。`compare-pages` 生成两张页面截图的离线对比报告。各命令的参数说明可通过 `uv run browser-pilot --help` 和 `uv run browser-pilot 命令 --help` 查看。

## 开发与验证

```sh
export UV_PROJECT_ENVIRONMENT="${TMPDIR:-/tmp}/venv"
uv sync --extra dev
uv run playwright install chromium
uv run pytest -q
python scripts/smoke_table_export.py
```

GitHub Actions 运行测试、配方检查以及真实 Chromium 浏览器烟测。
