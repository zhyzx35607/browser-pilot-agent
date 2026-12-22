# 使用运行时变量执行本地搜索任务

本示例用 [`search.yaml`](search.yaml) 操作同目录的 [`index.html`](index.html)。任务通过 `{{param:query}}` 和 `{{param:area}}` 接收搜索词与区域；页面只用浏览器内置的合成数据生成结果，不访问真实网站。

请先按主 README 安装项目依赖和 Playwright Chromium。下面的命令均从仓库根目录运行，产物与浏览器配置保存在临时目录，不需要修改示例 YAML。

## 启动本地页面

在仓库根目录打开一个终端并保持服务器运行。配方中的首次导航地址固定为此示例使用的本地 URL：

```sh
python3 -m http.server 18765 --bind 127.0.0.1 --directory examples/task_variables
```

## 传入变量并运行

在另一个终端从仓库根目录执行。`--var` 可重复指定，每个参数使用 `名称=值`；`--out` 保存报告、截图和提取结果：

```sh
OUT="${TMPDIR:-/tmp}/browser-pilot-task-variables"
PROFILE="${TMPDIR:-/tmp}/browser-pilot-task-variables-profile"
uv run browser-pilot recipe validate examples/task_variables/search.yaml
uv run browser-pilot recipe replay examples/task_variables/search.yaml \
  --var "query=图书馆" \
  --var "area=南区" \
  --profile "$PROFILE" --out "$OUT"
```

成功后，`$OUT/search-results.json` 和 `$OUT/search-results.csv` 会包含“南区社区图书馆亲子活动”的模拟结果，`$OUT/report.md` 保存运行报告。变量只在这次运行中提供，不需要把搜索内容写入 YAML。再次使用同一任务改查志愿者招募：

```sh
uv run browser-pilot recipe replay examples/task_variables/search.yaml \
  --var "query=志愿者" \
  --var "area=北区" \
  --profile "$PROFILE" --out "$OUT/volunteer-search"
```

第二次运行会得到“北区创意市集志愿者招募”，无需编辑任务文件。

`--param` 是 `--var` 的兼容别名；新命令建议使用 `--var`。模板仍使用 `{{param:名称}}`，例如 `{{param:query}}`。

## 缺少变量时的预检

下面的命令故意不传 `area`，预期以非零状态退出，提示第 3 步需要变量 `area`：

```sh
uv run browser-pilot recipe replay examples/task_variables/search.yaml \
  --var "query=图书馆" \
  --profile "$PROFILE" --out "$OUT/missing-variable"
```

预检会在启动浏览器前检查全部步骤，所以即使缺少的变量出现在后续填写步骤，也不会先打开页面或填写关键词。`recipe validate` 只校验 YAML 结构，不需要提供运行时变量。

## 导出可复用的独立脚本

导入为命名配方时，配方会保留 YAML 中的 localhost 导航地址和两个输入变量占位符：

```sh
uv run browser-pilot recipe create --file examples/task_variables/search.yaml \
  --name local-chinese-search --profile "$PROFILE"
uv run browser-pilot recipe script local-chinese-search \
  --profile "$PROFILE" --out "$OUT/search.py"
```

导出的 Python 脚本通过可重复的 `--var` 接收实参，导出时不需要提供变量，也不会写入上次运行的搜索词或区域。脚本使用配方中固定的导航地址，不接受配方运行命令的 `--url` 选项；本地服务器应继续保持运行。

脚本在当前目录的 `results/` 中写出提取结果。下面切换到产物目录运行，并通过 `--project` 复用仓库的已安装依赖：

```sh
PROJECT="$(pwd)"
(
  cd "$OUT"
  uv run --project "$PROJECT" python search.py \
    --var "query=市集" \
    --var "area=北区"
)
```

查看 `$OUT/results/search-results.json` 或 `$OUT/results/search-results.csv`，应包含“北区创意市集志愿者招募”。下次可传入 `--var "query=图书馆" --var "area=南区"`，同一个脚本会返回“南区社区图书馆亲子活动”，无需重新导出。脚本缺少必需变量时也会在启动浏览器前报错。

模板中的固定值仍会出现在导出脚本中；运行报告、提取结果和历史记录也可能保存运行时输入。请勿把真实敏感信息填入此示例，分享产物前检查内容。完成后，在服务器终端按 `Ctrl+C` 停止本地服务。
