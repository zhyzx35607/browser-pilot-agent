# 过期按钮文案导致的配方失败

这个完全离线的示例展示：页面按钮从“立即开始烹饪”更新为“查看步骤”后，仍检查旧文案的配方会失败。`outdated.yaml` 在第 2 步精确断言旧文案；`corrected.yaml` 更新断言，并使用稳定的 `#open-recipe` 选择器点击按钮，等待步骤出现后再验证结果。

在仓库根目录运行以下命令。示例页面是静态文件，不需要启动服务器、访问网络或提供登录信息；运行产物写入临时目录：

```sh
PAGE="file://$(pwd)/examples/recipe-failure/index.html"
OUT="${TMPDIR:-/tmp}/browser-pilot-recipe-failure"

uv run browser-pilot recipe replay examples/recipe-failure/outdated.yaml \
  --url "$PAGE" --out "$OUT/outdated"
```

第一条命令预期以状态码 `2` 失败。检查 `$OUT/outdated/failure.report.md` 可看到失败发生在第 2 步（断言），其前的导航步骤已完成。然后运行修正版：

```sh
uv run browser-pilot recipe validate examples/recipe-failure/corrected.yaml
uv run browser-pilot recipe replay examples/recipe-failure/corrected.yaml \
  --url "$PAGE" --out "$OUT/corrected"
```

修正版预期以状态码 `0` 完成，报告位于 `$OUT/corrected/report.md`。可从仓库根目录运行完整的真实浏览器检查：

```sh
uv run python scripts/smoke_recipe_failure_scene.py
```

检查程序会启动本地示例页面，用正式命令行入口运行失败和修正版配方，核对失败说明、截图和最终页面结果；无需访问外网或提供账号。
