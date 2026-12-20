"""Command-line interface for Browser Pilot."""

from __future__ import annotations

import argparse
import json
import shlex
import shutil
import sys
import webbrowser
from collections.abc import Mapping
from pathlib import Path

import yaml
from playwright.sync_api import Error as PlaywrightError

from .form_templates import cli as form_templates_cli
from .runner import (
    RecipeError,
    _failure_action_label,
    _failure_step_description,
    load_recipe,
    run_recipe,
)


class ChineseHelpFormatter(argparse.HelpFormatter):
    def _format_usage(self, usage, actions, groups, prefix=None):
        return super()._format_usage(
            usage, actions, groups, prefix="用法：" if prefix is None else prefix
        )


class ChineseArgumentParser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        kwargs["formatter_class"] = ChineseHelpFormatter
        super().__init__(*args, **kwargs)
        self._positionals.title = "位置参数"
        self._optionals.title = "选项"
        for action in self._actions:
            if action.dest == "help":
                action.help = "显示此帮助信息并退出"


def build_parser() -> argparse.ArgumentParser:
    parser = ChineseArgumentParser(
        prog="browser-pilot", description="运行可重复执行的浏览器任务"
    )
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="运行 YAML 浏览器任务")
    run.add_argument("recipe", type=Path, help="YAML 任务文件路径")
    run.add_argument("--url", help="覆盖任务中的首次导航地址")
    run.add_argument(
        "--out", type=Path, default=Path("results"), help="结果文件目录"
    )
    run.add_argument(
        "--page-change-report-dir", type=Path, metavar="目录",
        help="生成页面变化报告的目录",
    )
    run.add_argument(
        "--headed", action="store_true", help="运行期间显示 Chromium 窗口"
    )
    run.add_argument(
        "--review", action="store_true",
        help="运行后保留页面供人工检查和手动提交；按 Enter 退出并关闭浏览器（不会自动提交）",
    )
    session_source = run.add_mutually_exclusive_group()
    session_source.add_argument(
        "--session", metavar="名称", help="加载指定的已保存登录会话"
    )
    session_source.add_argument(
        "--storage-state", type=Path, metavar="JSON路径",
        help="从 Playwright 状态 JSON 文件加载登录状态",
    )
    run.add_argument(
        "--profile", type=Path, metavar="配置目录",
        help="指定已保存会话所在目录，也可设置 BROWSER_PILOT_PROFILE",
    )

    form_fill = commands.add_parser(
        "form-fill", help="根据一条 JSON 或 CSV 记录填写网页表单"
    )
    form_fill.add_argument("url", help="包含表单的网页地址")
    form_fill.add_argument(
        "--data", type=Path, required=True, help="JSON 或 CSV 记录文件"
    )
    form_fill.add_argument(
        "--out", type=Path, default=Path("results"), help="结果文件目录"
    )
    form_fill.add_argument(
        "--headed", action="store_true", help="查看表单时显示 Chromium 窗口"
    )
    form_fill.add_argument(
        "--submit",
        action="store_true",
        help="保存检查截图后提交表单",
    )

    form_fill_batch = commands.add_parser(
        "form-fill-batch",
        help="预览 CSV 数据并逐条填写、提交网页表单",
        description=(
            "先预览 CSV 的字段映射和每行数据。默认只预览，添加 --execute 后才会"
            "启动持久化 Chromium 会话，逐行填写并提交表单。"
        ),
        epilog=(
            "示例：browser-pilot form-fill-batch http://127.0.0.1:8000/form "
            "--csv records.csv --mapping mapping.json --profile ./browser-profile "
            "--out results --execute\n"
            "映射 JSON 以 CSV 列名为键，以网页字段标签、名称、ID 或 CSS 选择器为值。"
            "逐行结果（含网页反馈）默认写入 results/form-fill-report.json。"
        ),
    )
    form_fill_batch.add_argument("url", help="包含表单的网页地址")
    form_fill_batch.add_argument(
        "--csv", type=Path, required=True, help="包含多条记录的 CSV 文件"
    )
    form_fill_batch.add_argument(
        "--mapping", type=Path, help="CSV 列到网页字段的 JSON 映射文件"
    )
    form_fill_batch.add_argument(
        "--execute", action="store_true", help="预览后启动浏览器并逐条填写、提交"
    )
    form_fill_batch.add_argument(
        "--out", type=Path, default=Path("results"), help="行级结果报告输出目录"
    )
    form_fill_batch.add_argument(
        "--profile", type=Path, help="持久化 Chromium 用户配置目录"
    )
    form_fill_batch.add_argument(
        "--headed", action="store_true", help="显示 Chromium 窗口"
    )

    form_templates_cli.add_parser(commands)

    inspect_form = commands.add_parser(
        "inspect-form", help="列出可见表单字段并生成填写模板"
    )
    inspect_form.add_argument("url", help="包含表单的网页地址")
    inspect_form.add_argument(
        "--output", type=Path, default=Path("form-values.json"),
        help="可编辑的 JSON 模板路径（默认：form-values.json）",
    )
    inspect_form.add_argument(
        "--profile", type=Path, help="持久化 Chromium 用户配置目录"
    )
    inspect_form.add_argument(
        "--headed", action="store_true", help="检查表单时显示 Chromium 窗口"
    )

    form_map = commands.add_parser(
        "form-map", help="扫描网页表单并生成可定位的字段地图"
    )
    form_map.add_argument(
        "url", nargs="?", metavar="网页地址", help="表单页面地址，支持 HTTP 和 file://"
    )
    form_map.add_argument(
        "--out", type=Path, default=Path("results/form-map.json"),
        metavar="JSON路径", help="字段清单输出文件（默认：results/form-map.json）",
    )
    form_map.add_argument(
        "--locate", metavar="字段ID", help="扫描后定位指定字段，例如 field-1"
    )
    form_map.add_argument(
        "--interactive", action="store_true", help="打开字段地图侧栏，点击字段即可定位"
    )
    form_map.add_argument(
        "--headed", action="store_true", help="显示 Chromium 窗口"
    )
    form_map.add_argument(
        "--profile", type=Path, metavar="配置目录", help="复用指定的 Chromium 登录会话"
    )
    form_map.add_argument(
        "--cdp-url", metavar="调试地址",
        help="连接已打开的 Chromium，例如 http://127.0.0.1:9222",
    )

    form_json = commands.add_parser(
        "form-json", help="扫描网页表单并导出 JSON 字段清单"
    )
    form_json.add_argument(
        "url", metavar="网页地址", help="包含表单的 HTTP(S) 或 file:// 网页地址"
    )
    form_json.add_argument(
        "--out", type=Path, default=Path("results/forms.json"), metavar="JSON路径",
        help="字段清单输出文件（默认：results/forms.json）",
    )
    form_json.add_argument(
        "--headed", action="store_true", help="显示 Chromium 窗口"
    )
    form_json.add_argument(
        "--profile", type=Path, metavar="配置目录",
        help="复用指定的 Chromium 登录会话",
    )

    fill_form = commands.add_parser(
        "fill-form", help="填写带标签的表单控件并保留页面供检查"
    )
    fill_form.add_argument("url", help="包含表单的网页地址")
    fill_form.add_argument("--values", type=Path, required=True, help="JSON 字段值文件")
    fill_form.add_argument(
        "--review", action="store_true", required=True,
        help="保持浏览器窗口打开，以便检查并手动提交",
    )
    fill_form.add_argument(
        "--out", type=Path, default=Path("results"), help="结果文件目录"
    )
    fill_form.add_argument(
        "--profile", type=Path, help="持久化 Chromium 用户配置目录"
    )

    extract = commands.add_parser(
        "extract",
        help="按 YAML 配方提取网页表格并导出",
        description=(
            "启动 Chromium 打开网页并按 YAML 配方提取表格。配方须包含且仅包含一个 "
            "extract-table 步骤，并配置 selector 和非空 columns 映射，例如 "
            "extract-table: {selector: '#items', columns: {name: 'td:nth-child(1)'}}。"
            "extract-table.pagination 可配置分页：pagination.next 是下一页链接或按钮的 CSS "
            "选择器，pagination.max_pages 是最多采集的页数且包含起始页（默认：1），"
            "pagination.wait_ms 是点击后的额外等待毫秒数（默认：250），"
            "pagination.wait_for 是点击后等待可见的 CSS 选择器。"
            "--out 导出 CSV 或 JSON；同时在同一目录生成同名 .png 截图和 .report.md 报告。"
        ),
    )
    extract.add_argument(
        "recipe", type=Path, metavar="配方文件", help="YAML 提取配方文件路径"
    )
    extract.add_argument(
        "--out", type=Path, required=True, metavar="结果文件",
        help="CSV 或 JSON 结果路径（扩展名须为 .csv 或 .json）；另生成同名 .png 截图和 .report.md 报告",
    )
    extract.add_argument(
        "--url", metavar="网页地址", help="覆盖配方中的首次导航网页地址"
    )
    extract.add_argument(
        "--headed", action="store_true", help="运行期间显示 Chromium 窗口"
    )
    session_source = extract.add_mutually_exclusive_group()
    session_source.add_argument(
        "--session", metavar="名称", help="加载指定的已保存登录会话"
    )
    session_source.add_argument(
        "--storage-state", type=Path, metavar="JSON路径",
        help="从 Playwright 状态 JSON 文件加载登录状态",
    )
    extract.add_argument(
        "--profile", type=Path, metavar="配置目录",
        help="指定已保存会话所在目录，也可设置 BROWSER_PILOT_PROFILE",
    )

    edit = commands.add_parser(
        "edit", help="交互式创建表格提取任务"
    )
    edit.add_argument("url", help="包含待提取表格的网页地址")
    edit.add_argument("--out", type=Path, required=True, help="任务 YAML 输出路径")
    edit.add_argument("--format", choices=("csv", "json", "both"), default="csv")
    edit.add_argument(
        "--headless", action="store_true", help="选择表格时隐藏 Chromium 窗口"
    )

    table_export = commands.add_parser(
        "table-export",
        help="预览并导出网页中的分页 HTML 表格",
        description=(
            "复用持久化 Chromium 登录会话，先显示表头和最多五条示例记录；"
            "确认后只点击指定的下一页按钮并保存 CSV 与采集说明。多页采集必须提供 "
            "--next-selector；--max-pages 包含当前/起始页，默认是 1。"
        ),
        epilog=(
            "示例：browser-pilot table-export https://example.com/orders "
            "--table-selector '#orders' --next-selector '#next-page' "
            "--max-pages 20 --out orders.csv\n"
            "连接当前 Chromium 页面并交互选择表格："
            "browser-pilot table-export --cdp-url http://127.0.0.1:9222 "
            "--out orders.csv\n"
            "登录后可用 --profile 指定共用的 Chromium 配置目录。"
        ),
    )
    table_export.add_argument(
        "url", nargs="?", metavar="网页地址", help="包含 HTML 表格的网页地址"
    )
    table_export.add_argument(
        "--table-selector", "--selector", "--table", dest="table_selector",
        metavar="CSS选择器", help="目标 HTML 表格的 CSS 选择器",
    )
    table_export.add_argument(
        "--table-index", "--index", dest="table_index", type=_positive_int,
        metavar="编号",
        help="按可见表格编号选择目标表格（从 1 开始，省略时交互选择）",
    )
    table_export.add_argument(
        "--cdp-url", metavar="调试地址",
        help="连接已打开的 Chromium 并选择当前页面中的可见表格",
    )
    table_export.add_argument(
        "--out", type=Path, default=Path("table-export.csv"),
        metavar="CSV路径", help="CSV 输出路径（默认：table-export.csv）",
    )
    table_export.add_argument(
        "--next-selector", "--next", dest="next_selector",
        metavar="CSS选择器",
        help="多页采集时必须提供的下一页链接或按钮 CSS 选择器；省略时只采集当前页",
    )
    table_export.add_argument(
        "--max-pages", "--pages", dest="max_pages", type=_positive_int, default=1,
        metavar="页数", help="最多采集的页数，包含当前/起始页（默认：1）",
    )
    table_export.add_argument(
        "--profile", type=Path,
        metavar="配置目录",
        help="持久化 Chromium 用户配置目录，也可设置环境变量 BROWSER_PILOT_PROFILE",
    )
    browser_visibility = table_export.add_mutually_exclusive_group()
    browser_visibility.add_argument(
        "--headed", action="store_true", help="选择和导出期间显示 Chromium 窗口"
    )
    browser_visibility.add_argument(
        "--headless", action="store_true", help="选择和导出期间隐藏 Chromium 窗口"
    )

    page_export = commands.add_parser(
        "page-export",
        help="将网页保存为包含标题和来源网址的整页 PDF 阅读稿",
        epilog=(
            "示例：browser-pilot page-export https://example.com/article "
            "--out results/article.pdf\n"
            "需要登录的页面可添加 --profile 指定共享的 Chromium 配置目录。"
        ),
    )
    page_export.add_argument("url", metavar="网页地址", help="要导出为 PDF 的网页地址")
    page_export.add_argument(
        "--out", type=Path, default=Path("网页阅读稿.pdf"), metavar="PDF路径",
        help="PDF 文件输出路径（默认：网页阅读稿.pdf）",
    )
    page_export.add_argument(
        "--profile", type=Path, metavar="配置目录",
        help="复用持久化 Chromium 登录配置目录；也可设置 BROWSER_PILOT_PROFILE",
    )
    page_export.add_argument(
        "--timeout", type=_positive_int, default=30_000, metavar="毫秒",
        help="网页加载时限（默认：30000）",
    )
    page_export.add_argument(
        "--landscape", action="store_true", help="使用 A4 横向页面（默认：纵向）"
    )
    page_export_background = page_export.add_mutually_exclusive_group()
    page_export_background.add_argument(
        "--background", dest="print_background", action="store_true",
        help="打印网页背景图形（默认：开启）",
    )
    page_export_background.add_argument(
        "--no-background", dest="print_background", action="store_false",
        help="不打印网页背景图形",
    )
    page_export.set_defaults(print_background=True)
    page_export.add_argument(
        "--headed", action="store_true", help="显示 Chromium 窗口，沿用已保存的登录状态"
    )

    page_snapshot = commands.add_parser(
        "page-snapshot",
        help="截取网页并生成标题、网址和加载结果报告",
        epilog=(
            "示例：browser-pilot page-snapshot http://127.0.0.1:8000/ "
            "--out results/page.png\n"
            "默认在截图旁生成同名 Markdown 报告；可用 --profile 复用登录状态。"
        ),
    )
    page_snapshot.add_argument("url", metavar="网页地址", help="要打开并截取的网页地址")
    page_snapshot.add_argument(
        "--out", type=Path, default=Path("网页快照.png"), metavar="PNG路径",
        help="截图输出路径（默认：网页快照.png）",
    )
    page_snapshot.add_argument(
        "--report", type=Path, metavar="报告路径",
        help="Markdown 报告路径（默认：与截图同名的 .md 文件）",
    )
    page_snapshot.add_argument(
        "--profile", type=Path, metavar="配置目录",
        help="复用持久化 Chromium 登录配置目录；也可设置 BROWSER_PILOT_PROFILE",
    )
    page_snapshot.add_argument(
        "--timeout", type=_positive_int, default=30_000, metavar="毫秒",
        help="网页加载时限（默认：30000）",
    )
    page_snapshot.add_argument(
        "--headed", action="store_true", help="显示 Chromium 窗口，沿用已保存的登录状态"
    )

    console_errors = commands.add_parser(
        "console-errors",
        help="检查网页控制台错误并生成 Markdown 报告",
    )
    console_errors.add_argument("url", metavar="网页地址", help="要检查的网页地址")
    console_errors.add_argument(
        "--out", type=Path, default=Path("results/console-errors.md"),
        metavar="Markdown路径", help="Markdown 报告路径（默认：results/console-errors.md）",
    )
    console_errors.add_argument(
        "--timeout", type=_positive_int, default=30_000, metavar="毫秒",
        help="网页加载时限（默认：30000）",
    )
    console_errors.add_argument(
        "--headed", action="store_true", help="显示 Chromium 窗口，沿用已保存的登录状态"
    )
    console_errors.add_argument(
        "--profile", type=Path, metavar="配置目录",
        help="复用持久化 Chromium 登录配置目录；也可设置 BROWSER_PILOT_PROFILE",
    )

    page_screenshots = commands.add_parser(
        "page-screenshots", help="从网址清单逐页保存网页截图"
    )
    page_screenshots.add_argument(
        "--urls-file", type=Path, required=True, metavar="文本文件",
        help="逐行列出网页地址的 UTF-8 文本文件",
    )
    page_screenshots.add_argument(
        "--out", type=Path, required=True, metavar="目录", help="截图输出目录"
    )
    page_screenshots.add_argument(
        "--timeout", type=_positive_int, default=30_000, metavar="毫秒",
        help="每个页面的最长加载和截图时间（默认：30000）",
    )
    page_screenshots.add_argument(
        "--profile", type=Path, metavar="配置目录",
        help="复用持久化 Chromium 登录配置目录",
    )
    page_screenshots.add_argument(
        "--headed", action="store_true", help="显示 Chromium 窗口"
    )

    page_pdfs = commands.add_parser(
        "page-pdfs", help="从网址清单逐页保存包含标题和来源的 PDF"
    )
    page_pdfs.add_argument(
        "--urls-file", type=Path, required=True, metavar="文本文件",
        help="逐行列出网页地址的 UTF-8 文本文件",
    )
    page_pdfs.add_argument(
        "--out", type=Path, required=True, metavar="目录", help="PDF 输出目录"
    )
    page_pdfs.add_argument(
        "--timeout", type=_positive_int, default=30_000, metavar="毫秒",
        help="每个页面的最长加载时间（默认：30000）",
    )
    page_pdfs.add_argument(
        "--profile", type=Path, metavar="配置目录",
        help="复用持久化 Chromium 登录配置目录",
    )
    page_pdfs.add_argument(
        "--headed", action="store_true", help="显示 Chromium 窗口"
    )

    tables = commands.add_parser(
        "tables",
        help="table-export 的兼容别名",
        description=(
            "table-export 的兼容别名。默认只采集当前页；多页采集必须提供 "
            "--next-selector；--pages 包含当前/起始页，默认是 1。"
        ),
    )
    tables.add_argument("url", metavar="网页地址", help="包含表格的网页地址")
    tables.add_argument(
        "--table-selector", "--selector", "--table", dest="table_selector",
        metavar="CSS选择器", help="目标 HTML 表格的 CSS 选择器"
    )
    tables.add_argument(
        "--table-index", "--index", dest="table_index", type=_positive_int,
        metavar="编号", help="按可见表格编号选择目标表格（从 1 开始，省略时交互选择）"
    )
    tables.add_argument(
        "--next-selector", "--next", dest="next_selector",
        metavar="CSS选择器",
        help="多页采集时必须提供的下一页链接或按钮 CSS 选择器；省略时只采集当前页",
    )
    tables.add_argument(
        "--pages", "--max-pages", dest="pages", type=_positive_int, default=1,
        metavar="页数", help="最多采集的页数，包含当前/起始页（默认：1）"
    )
    tables.add_argument(
        "--out", type=Path, default=Path("tables.csv"),
        metavar="CSV路径", help="CSV 输出路径（默认：tables.csv）"
    )
    tables.add_argument(
        "--profile", type=Path,
        metavar="配置目录",
        help="持久化 Chromium 用户配置目录，也可设置环境变量 BROWSER_PILOT_PROFILE"
    )
    tables_visibility = tables.add_mutually_exclusive_group()
    tables_visibility.add_argument(
        "--headed", action="store_true", help="显示 Chromium 窗口"
    )
    tables_visibility.add_argument(
        "--headless", action="store_true", help="隐藏 Chromium 窗口（默认）"
    )

    demo = commands.add_parser("demo", help="运行本地表单演示")
    demo.add_argument("--out", type=Path, default=Path("results"), help="结果文件目录")
    demo.add_argument("--headed", action="store_true", help="演示期间显示 Chromium 窗口")

    record = commands.add_parser("record", help="将浏览器操作录制为可编辑的 YAML 任务")
    record.add_argument("url", help="起始网页地址")
    record.add_argument(
        "--output", type=Path, default=Path("recipe.yaml"), help="任务文件输出路径"
    )
    record.add_argument(
        "--profile", type=Path, metavar="配置目录",
        help="复用持久化 Chromium 会话，也可设置 BROWSER_PILOT_PROFILE",
    )
    record.add_argument(
        "--headless", action="store_true", help="隐藏 Chromium 窗口（适合自动化录制）"
    )
    record.add_argument(
        "--stop-after", type=_positive_float, metavar="秒",
        help="到时自动结束录制并保存，适合脚本化验证",
    )

    recipe_manager = commands.add_parser(
        "recipe", help="录制、查看、执行或删除命名配方，并查看运行记录"
    )
    recipe_commands = recipe_manager.add_subparsers(
        dest="recipe_command", required=True
    )
    recipe_record = recipe_commands.add_parser(
        "record", help="录制网页操作并保存为命名配方"
    )
    recipe_record.add_argument("name", metavar="名称", help="配方名称")
    recipe_record.add_argument("url", metavar="起始网址", help="录制的起始网页地址")
    recipe_record.add_argument(
        "--profile", type=Path, metavar="配置目录",
        help="配方保存目录所用的浏览器配置，也可设置 BROWSER_PILOT_PROFILE",
    )
    recipe_record.add_argument(
        "--headless", action="store_true", help="隐藏浏览器（适合自动化录制）"
    )
    recipe_record.add_argument(
        "--stop-after", type=_positive_float, metavar="秒",
        help="到时自动结束录制并保存，适合脚本化验证",
    )

    recipe_commands.add_parser("list", help="列出已保存的命名配方").add_argument(
        "--profile", type=Path, metavar="配置目录",
        help="配方所在的浏览器配置目录",
    )

    recipe_history = recipe_commands.add_parser(
        "history", help="查看命名配方的运行记录"
    )
    history_commands = recipe_history.add_subparsers(
        dest="history_command", required=True
    )
    history_list = history_commands.add_parser(
        "list", help="列出运行记录"
    )
    history_list.add_argument(
        "--profile", type=Path, metavar="配置目录",
        help="运行记录所在的浏览器配置目录",
    )
    history_show = history_commands.add_parser(
        "show", help="查看运行记录详情"
    )
    history_show.add_argument("run_id", metavar="运行记录ID", help="运行记录 ID")
    history_show.add_argument(
        "--json", action="store_true", help="以 JSON 输出完整运行记录"
    )
    history_show.add_argument(
        "--profile", type=Path, metavar="配置目录",
        help="运行记录所在的浏览器配置目录",
    )
    history_open = history_commands.add_parser(
        "open", help="在浏览器中打开运行记录"
    )
    history_open.add_argument("run_id", metavar="运行记录ID", help="运行记录 ID")
    history_open.add_argument(
        "--profile", type=Path, metavar="配置目录",
        help="运行记录所在的浏览器配置目录",
    )

    recipe_create = recipe_commands.add_parser(
        "create", help="从网页操作参数创建命名配方"
    )
    recipe_create.add_argument(
        "name", nargs="?", metavar="名称或YAML路径",
        help="配方名称；也可提供已有 YAML 文件路径",
    )
    recipe_create.add_argument(
        "--name", dest="recipe_name", metavar="名称",
        help="从 YAML 文件创建时指定命名配方名称",
    )
    recipe_create.add_argument(
        "--file", "--from", "--recipe", dest="source", type=Path,
        metavar="YAML路径", help="导入已有 YAML 配方",
    )
    recipe_create.add_argument(
        "--url", metavar="网页地址", help="创建首个 navigate 步骤的地址",
    )
    recipe_create.add_argument(
        "--click", action="append", default=[], metavar="CSS选择器",
        help="追加 click 步骤；可重复指定",
    )
    recipe_create.add_argument(
        "--fill", action="append", default=[], metavar="选择器=值",
        help="追加 fill 步骤；可重复指定",
    )
    recipe_create.add_argument(
        "--select", action="append", default=[], metavar="选择器=值",
        help="追加 select 步骤；可重复指定",
    )
    recipe_create.add_argument(
        "--wait", "--wait-for", dest="wait_for", action="append", default=[],
        metavar="CSS选择器", help="追加 wait-for 步骤；可重复指定",
    )
    recipe_create.add_argument(
        "--extract", action="append", default=[], metavar="CSS选择器",
        help="追加读取匹配元素的 extract 步骤（默认字段：text、href）；可重复指定",
    )
    recipe_create.add_argument(
        "--format", choices=("json", "csv", "both"), default="json",
        help="extract 步骤的结果格式（默认：json）",
    )
    recipe_create.add_argument(
        "--output", "--out", "--export", dest="output", type=Path,
        metavar="路径", help="生成的 YAML 文件路径（默认保存到命名配方目录）",
    )
    recipe_create.add_argument(
        "--profile", type=Path, metavar="配置目录",
        help="配方保存目录，也可设置 BROWSER_PILOT_PROFILE",
    )

    recipe_validate = recipe_commands.add_parser(
        "validate", help="校验命名配方或 YAML 配方文件"
    )
    recipe_validate.add_argument(
        "target", metavar="名称或YAML路径", help="命名配方名称或 YAML 文件路径"
    )
    recipe_validate.add_argument(
        "--profile", type=Path, metavar="配置目录",
        help="命名配方所在的配置目录",
    )

    recipe_show = recipe_commands.add_parser(
        "show", aliases=["preview"], help="预览命名配方的操作步骤"
    )
    recipe_show.add_argument("name", metavar="名称", help="配方名称")
    recipe_show.add_argument(
        "--profile", type=Path, metavar="配置目录", help="配方所在的浏览器配置目录"
    )

    recipe_edit = recipe_commands.add_parser(
        "edit", help="修改命名配方中的选择器或输入值并保存"
    )
    recipe_edit.add_argument("name", metavar="名称", help="配方名称")
    recipe_edit.add_argument(
        "--set", action="append", required=True, metavar="步骤.字段=值",
        help="修改指定步骤的 selector 或 value，例如 2.selector=#email；可重复指定",
    )
    recipe_edit.add_argument(
        "--profile", type=Path, metavar="配置目录", help="配方所在的浏览器配置目录"
    )

    recipe_script = recipe_commands.add_parser(
        "script", help="预览或导出命名配方的 Playwright Python 脚本"
    )
    recipe_script.add_argument("name", metavar="名称", help="配方名称")
    recipe_script.add_argument(
        "--out", type=Path, metavar="脚本路径",
        help="保存脚本文件（省略时将脚本输出到标准输出）",
    )
    recipe_script.add_argument(
        "--profile", type=Path, metavar="配置目录", help="配方所在的浏览器配置目录"
    )

    recipe_delete = recipe_commands.add_parser("delete", help="删除命名配方")
    recipe_delete.add_argument("name", metavar="名称", help="配方名称")
    recipe_delete.add_argument(
        "--profile", type=Path, metavar="配置目录", help="配方所在的浏览器配置目录"
    )

    recipe_run = recipe_commands.add_parser(
        "run",
        help="执行命名配方",
        description=(
            "执行命名配方。extract-table.pagination 可配置 pagination.next 下一页选择器、"
            "pagination.max_pages 页数上限（包含起始页，默认：1）、pagination.wait_ms "
            "翻页后的额外等待毫秒数（默认：250）和 pagination.wait_for 翻页后等待可见的 CSS 选择器。"
            "运行摘要会报告每个提取实际访问的页数和停止信息；统计未提供停止原因时"
            "显示“停止原因：未提供”。"
        ),
    )
    recipe_run.add_argument("name", metavar="名称", help="配方名称")
    recipe_run.add_argument("--url", metavar="网页地址", help="覆盖配方首次导航地址")
    recipe_session_source = recipe_run.add_mutually_exclusive_group()
    recipe_session_source.add_argument(
        "--session", metavar="名称", help="加载指定的已保存登录会话"
    )
    recipe_session_source.add_argument(
        "--storage-state", type=Path, metavar="JSON路径",
        help="从 Playwright 状态 JSON 文件加载登录状态",
    )
    recipe_run.add_argument(
        "--param", action="append", default=[], metavar="键=值",
        help="替换配方中的 {{param:键}}，可重复指定",
    )
    recipe_run.add_argument(
        "--out", type=Path, default=Path("results"), metavar="目录",
        help="执行结果目录（默认：results）",
    )
    recipe_run.add_argument(
        "--page-change-report-dir", type=Path, metavar="目录",
        help="生成页面变化报告的目录",
    )
    recipe_run.add_argument("--headed", action="store_true", help="显示 Chromium 窗口")
    recipe_run.add_argument(
        "--review", action="store_true",
        help="运行后保留页面供人工检查和手动提交；按 Enter 退出并关闭浏览器（不会自动提交）",
    )
    recipe_run.add_argument(
        "--profile", type=Path, metavar="配置目录",
        help="配方和浏览器会话所在目录，也可设置 BROWSER_PILOT_PROFILE",
    )
    recipe_run.add_argument(
        "--export", "--output-file", dest="output_file", type=Path,
        metavar="CSV或JSON路径",
        help="直接导出唯一的 extract-table 步骤；扩展名须为 .csv 或 .json，截图和报告仍写入 --out",
    )

    recipe_replay = recipe_commands.add_parser(
        "replay",
        help="重放命名配方或 YAML 配方文件",
        description=(
            "重放命名配方或 YAML 配方文件。extract-table.pagination 可配置 "
            "pagination.next 下一页选择器、pagination.max_pages 页数上限（包含起始页，"
            "默认：1）、pagination.wait_ms 翻页后的额外等待毫秒数（默认：250）和 pagination.wait_for "
            "翻页后等待可见的 CSS 选择器。运行摘要会报告每个提取实际访问的页数和停止信息；"
            "统计未提供停止原因时显示“停止原因：未提供”。"
        ),
    )
    recipe_replay.add_argument(
        "target", metavar="名称或YAML路径", help="命名配方名称或 YAML 文件路径"
    )
    recipe_replay.add_argument("--url", metavar="网页地址", help="覆盖首次导航地址")
    recipe_replay_session = recipe_replay.add_mutually_exclusive_group()
    recipe_replay_session.add_argument(
        "--session", metavar="名称", help="加载指定的已保存登录会话"
    )
    recipe_replay_session.add_argument(
        "--storage-state", type=Path, metavar="JSON路径",
        help="从 Playwright 状态 JSON 文件加载登录状态",
    )
    recipe_replay.add_argument(
        "--param", action="append", default=[], metavar="键=值",
        help="替换配方中的 {{param:键}}，可重复指定",
    )
    recipe_replay.add_argument(
        "--out", type=Path, default=Path("results"), metavar="目录",
        help="执行结果目录（默认：results）",
    )
    recipe_replay.add_argument(
        "--page-change-report-dir", type=Path, metavar="目录",
        help="生成页面变化报告的目录",
    )
    recipe_replay.add_argument(
        "--export", "--output-file", dest="output_file", type=Path,
        metavar="CSV或JSON路径",
        help="直接导出唯一的 extract-table 步骤；扩展名须为 .csv 或 .json，截图和报告仍写入 --out",
    )
    recipe_replay.add_argument("--headed", action="store_true", help="显示 Chromium 窗口")
    recipe_replay.add_argument(
        "--review", action="store_true",
        help="运行后保留页面供人工检查和手动提交；按 Enter 退出并关闭浏览器（不会自动提交）",
    )
    recipe_replay.add_argument(
        "--profile", type=Path, metavar="配置目录",
        help="配方和浏览器会话所在目录，也可设置 BROWSER_PILOT_PROFILE",
    )

    compare = commands.add_parser(
        "compare-pages", help="对比网页截图并生成离线视觉报告"
    )
    compare.add_argument("url", help="用于对比截图的网页地址")
    source = compare.add_mutually_exclusive_group(required=True)
    source.add_argument("--compare-url", help="使用相同视口尺寸截取的另一个网页地址")
    source.add_argument(
        "--baseline", type=Path,
        help="已保存的 PNG 截图，或包含 desktop.png/mobile.png 的目录",
    )
    compare.add_argument("--out", type=Path, required=True, help="对比结果输出目录")
    selection = compare.add_mutually_exclusive_group()
    selection.add_argument("--selector", help="仅截取匹配该 CSS 选择器的元素")
    selection.add_argument(
        "--region", type=_parse_region, help="截取视口区域，格式为 x,y,width,height"
    )
    compare.add_argument(
        "--enable-animations", action="store_true", help="截取期间保留网页动画"
    )
    compare.add_argument("--launch", action="store_true", help="在浏览器中打开生成的报告")

    screenshot_compare = commands.add_parser(
        "screenshot-compare", help="保存网页截图并比较前后变化"
    )
    screenshot_compare_commands = screenshot_compare.add_subparsers(
        dest="screenshot_compare_command", required=True
    )
    screenshot_save = screenshot_compare_commands.add_parser(
        "save", help="在持久化浏览器会话中保存网页截图"
    )
    screenshot_save.add_argument("url", help="要截图的网页地址")
    screenshot_save.add_argument(
        "--out", type=Path, required=True, metavar="PNG路径", help="截图文件输出路径"
    )
    screenshot_save.add_argument(
        "--info-out", type=Path, metavar="JSON路径",
        help="页面标题、最终网址等信息的 JSON 输出路径（默认与 PNG 同名）",
    )
    screenshot_save.add_argument(
        "--profile", type=Path, metavar="配置目录",
        help="复用持久化 Chromium 登录配置目录，也可设置 BROWSER_PILOT_PROFILE",
    )
    screenshot_save.add_argument(
        "--viewport", type=_parse_viewport, default=(1280, 800), metavar="宽x高",
        help="浏览器视口尺寸（默认：1280x800）",
    )
    screenshot_save.add_argument(
        "--first-screen", action="store_true", help="仅保存首屏（默认保存整个网页）"
    )
    screenshot_save.add_argument(
        "--timeout", type=_positive_int, default=30_000, metavar="毫秒",
        help="网页加载和截图时限（默认：30000）",
    )
    screenshot_save.add_argument(
        "--headed", action="store_true", help="显示 Chromium 窗口并沿用登录状态"
    )

    screenshot_compare_run = screenshot_compare_commands.add_parser(
        "compare", help="比较两张已保存截图并生成差异图"
    )
    screenshot_compare_run.add_argument("before", type=Path, metavar="前一张截图")
    screenshot_compare_run.add_argument("after", type=Path, metavar="后一张截图")
    screenshot_compare_run.add_argument(
        "--out", type=Path, required=True, metavar="结果目录",
        help="并排图、差异图和离线报告输出目录",
    )
    screenshot_compare_run.add_argument(
        "--launch", action="store_true", help="在浏览器中打开生成的对比报告"
    )

    screenshot_compare_urls = screenshot_compare_commands.add_parser(
        "urls", help="直接截取两个网址并生成视觉差异报告"
    )
    screenshot_compare_urls.add_argument(
        "before_url", metavar="前一版本网址", help="页面改动前的网址"
    )
    screenshot_compare_urls.add_argument(
        "after_url", metavar="后一版本网址", help="页面改动后的网址"
    )
    screenshot_compare_urls.add_argument(
        "--out", type=Path, required=True, metavar="结果目录",
        help="前后截图、差异图和离线报告的输出目录",
    )
    screenshot_compare_urls.add_argument(
        "--viewport", type=_parse_viewport, default=(1280, 800), metavar="宽x高",
        help="两个网页使用相同的浏览器视口尺寸（默认：1280x800）",
    )
    screenshot_capture = screenshot_compare_urls.add_mutually_exclusive_group()
    screenshot_capture.add_argument(
        "--full-page", dest="full_page", action="store_true", default=True,
        help="截取整个网页（默认）",
    )
    screenshot_capture.add_argument(
        "--first-screen", dest="full_page", action="store_false",
        help="仅截取视口内的首屏",
    )
    screenshot_compare_urls.add_argument(
        "--profile", type=Path, metavar="配置目录",
        help="复用持久化 Chromium 登录配置目录，也可设置 BROWSER_PILOT_PROFILE",
    )
    screenshot_compare_urls.add_argument(
        "--timeout", type=_positive_int, default=30_000, metavar="毫秒",
        help="每个网页的最长加载和截图时限（默认：30000）",
    )
    screenshot_compare_urls.add_argument(
        "--headed", action="store_true", help="显示 Chromium 窗口并沿用登录状态"
    )
    screenshot_compare_urls.add_argument(
        "--launch", action="store_true", help="在浏览器中打开生成的对比报告"
    )

    annotated_capture = commands.add_parser(
        "annotated-capture",
        help="截取网页并添加框选、箭头和文字标注",
        description=(
            "在现有 Chromium 会话中截取网页，在真实浏览器编辑页添加标注，"
            "保存带标注的 PNG 并保留原始截图。"
        ),
    )
    annotated_capture.add_argument("url", nargs="?", help="要截取的网页地址；重新编辑时省略")
    annotated_capture.add_argument(
        "--edit", type=Path, metavar="原图PNG", help="直接打开已有原始截图继续编辑"
    )
    annotated_capture.add_argument(
        "--out", type=Path, required=True, metavar="标注PNG", help="标注图片保存路径"
    )
    annotated_capture.add_argument(
        "--original", type=Path, metavar="原图PNG", help="指定原始截图保存路径"
    )
    annotated_capture.add_argument(
        "--profile", type=Path, metavar="配置目录",
        help="复用持久化 Chromium 登录配置目录，也可设置 BROWSER_PILOT_PROFILE",
    )
    annotated_capture.add_argument(
        "--first-screen", action="store_true", help="只截取网页首屏（默认截取整页）"
    )
    annotated_capture.add_argument(
        "--timeout", type=_positive_int, default=30_000, metavar="毫秒",
        help="网页加载和截图时限（默认：30000）",
    )
    annotated_capture.add_argument(
        "--headless", action="store_true", help="隐藏 Chromium 窗口（适合自动化烟测）"
    )

    visual_baseline = commands.add_parser(
        "visual-baseline", help="为网页保存手机和桌面视觉基线"
    )
    visual_baseline.add_argument("url", help="要保存视觉基线的网页地址")
    visual_baseline.add_argument(
        "--out", type=Path, required=True, help="基线目录；其中已有基线时须显式指定 --update"
    )
    visual_baseline.add_argument(
        "--desktop", type=_parse_viewport, default=(1440, 900), metavar="宽x高",
        help="桌面视口尺寸（默认：1440x900）",
    )
    visual_baseline.add_argument(
        "--mobile", type=_parse_viewport, default=(390, 844), metavar="宽x高",
        help="手机视口尺寸（默认：390x844）",
    )
    baseline_capture = visual_baseline.add_mutually_exclusive_group()
    baseline_capture.add_argument(
        "--full-page", dest="full_page", action="store_true", default=True,
        help="拍摄整个网页（默认）",
    )
    baseline_capture.add_argument(
        "--first-screen", dest="full_page", action="store_false", help="仅拍摄首屏"
    )
    visual_baseline.add_argument(
        "--timeout", type=_positive_int, default=30_000, metavar="毫秒",
        help="每个页面最长加载和截图时间（默认：30000）",
    )
    visual_baseline.add_argument(
        "--profile", type=Path,
        help="复用持久化 Chromium 登录配置目录，也可设置 BROWSER_PILOT_PROFILE",
    )
    visual_baseline.add_argument("--headed", action="store_true", help="显示浏览器窗口，以便登录")
    visual_baseline.add_argument(
        "--update", action="store_true", help="明确更新目录中已有的视觉基线"
    )

    visual_compare = commands.add_parser(
        "visual-compare", help="用相同采集设置比较网页与已保存基线"
    )
    visual_compare.add_argument("baseline", type=Path, help="visual-baseline 创建的基线目录")
    visual_compare.add_argument("--out", type=Path, required=True, help="离线报告输出目录")
    visual_compare.add_argument("--url", help="比较时使用另一版本的网页地址")
    visual_compare.add_argument(
        "--timeout", type=_positive_int, metavar="毫秒", help="覆盖基线中的页面加载和截图时限"
    )
    visual_compare.add_argument(
        "--profile", type=Path,
        help="复用持久化 Chromium 登录配置目录，也可设置 BROWSER_PILOT_PROFILE",
    )
    visual_compare.add_argument("--headed", action="store_true", help="显示浏览器窗口，以便登录")
    visual_compare.add_argument("--launch", action="store_true", help="在浏览器中打开生成的报告")

    watch = commands.add_parser(
        "watch", aliases=["网页监控"], help="保存并检查网页可见内容（网页监控）"
    )
    watch_commands = watch.add_subparsers(dest="watch_command", required=True)

    watch_add = watch_commands.add_parser(
        "add", aliases=["添加"], help="保存网页内容及初始基准"
    )
    watch_add.add_argument("name", help="监控项名称")
    watch_add.add_argument("url", help="网页地址")
    watch_add.add_argument(
        "--selector", "--选择器", dest="selector", required=True,
        help="可见内容的 CSS 选择器",
    )
    watch_add.add_argument(
        "--screenshot", "--截图", dest="screenshot", action="store_true",
        help="同时保存基准截图",
    )
    watch_add.add_argument(
        "--headed", "--显示浏览器", dest="headed", action="store_true",
        help="截取期间显示 Chromium 窗口",
    )
    watch_add.add_argument(
        "--profile", "--配置目录", dest="profile", type=Path,
        help="持久化 Chromium 用户配置目录",
    )

    watch_commands.add_parser(
        "list", aliases=["列表"], help="列出已保存的网页监控项"
    )

    watch_check = watch_commands.add_parser(
        "check", aliases=["检查"], help="将网页内容与已确认的基准进行对比"
    )
    watch_check.add_argument("name", help="已保存的监控项名称")
    watch_check.add_argument(
        "--screenshot", "--截图", dest="screenshot", action="store_true",
        help="同时保存当前截图",
    )
    watch_check.add_argument(
        "--report", "--报告", dest="report", type=Path,
        help="HTML 报告路径（Markdown 报告使用同名 .md 文件）",
    )
    watch_check.add_argument(
        "--headed", "--显示浏览器", dest="headed", action="store_true",
        help="截取期间显示 Chromium 窗口",
    )
    watch_check.add_argument(
        "--profile", "--配置目录", dest="profile", type=Path,
        help="持久化 Chromium 用户配置目录",
    )

    watch_accept = watch_commands.add_parser(
        "accept", aliases=["确认"], help="将当前网页内容设为新基准"
    )
    watch_accept.add_argument("name", help="已保存的监控项名称")
    watch_accept.add_argument(
        "--screenshot", "--截图", dest="screenshot", action="store_true",
        help="同时保存新基准截图",
    )
    watch_accept.add_argument(
        "--headed", "--显示浏览器", dest="headed", action="store_true",
        help="截取期间显示 Chromium 窗口",
    )
    watch_accept.add_argument(
        "--profile", "--配置目录", dest="profile", type=Path,
        help="持久化 Chromium 用户配置目录",
    )

    watch_remove = watch_commands.add_parser(
        "remove", aliases=["删除"], help="删除已保存的网页监控项"
    )
    watch_remove.add_argument("name", help="已保存的监控项名称")

    bookmarks = commands.add_parser(
        "bookmark", help="收藏并重新打开浏览器会话中的网页"
    )
    bookmark_commands = bookmarks.add_subparsers(
        dest="bookmark_command", required=True
    )

    bookmark_save = bookmark_commands.add_parser(
        "save", help="收藏浏览器当前页面，可先指定起始地址"
    )
    bookmark_save.add_argument(
        "--url", metavar="网页地址", help="先打开此地址；省略时可在浏览器中自行导航"
    )
    bookmark_save.add_argument("--note", metavar="备注", help="可选中文备注")
    bookmark_save.add_argument(
        "--profile", type=Path, metavar="配置目录",
        help="持久化 Chromium 配置目录，也可设置 BROWSER_PILOT_PROFILE",
    )
    bookmark_save.add_argument(
        "--headless", action="store_true", help="隐藏浏览器并立即收藏（需提供 --url）"
    )

    bookmark_list = bookmark_commands.add_parser(
        "list", help="列出当前浏览器配置中的网页收藏"
    )
    bookmark_list.add_argument(
        "--profile", type=Path, metavar="配置目录",
        help="持久化 Chromium 配置目录，也可设置 BROWSER_PILOT_PROFILE",
    )

    bookmark_delete = bookmark_commands.add_parser(
        "delete", help="删除指定网页收藏"
    )
    bookmark_delete.add_argument("id", metavar="书签编号", help="收藏列表中的书签编号")
    bookmark_delete.add_argument(
        "--profile", type=Path, metavar="配置目录",
        help="持久化 Chromium 配置目录，也可设置 BROWSER_PILOT_PROFILE",
    )

    bookmark_open = bookmark_commands.add_parser(
        "open", help="在持久化 Chromium 会话中重新打开收藏页面"
    )
    bookmark_open.add_argument("id", metavar="书签编号", help="要重新打开的书签编号")
    bookmark_open.add_argument(
        "--profile", type=Path, metavar="配置目录",
        help="持久化 Chromium 配置目录，也可设置 BROWSER_PILOT_PROFILE",
    )
    bookmark_open.add_argument(
        "--headless", action="store_true", help="隐藏浏览器并在页面加载后返回"
    )

    sessions = commands.add_parser(
        "session", help="保存、查看、加载或删除命名浏览器登录会话"
    )
    session_commands = sessions.add_subparsers(
        dest="session_command", required=True
    )

    session_save = session_commands.add_parser(
        "save", help="打开浏览器手动登录并保存会话"
    )
    session_save.add_argument("name", metavar="名称", help="要保存的会话名称")
    session_save.add_argument(
        "--url", metavar="网页地址", help="打开指定网页；省略时可在浏览器中自行导航"
    )
    session_save.add_argument(
        "--profile", type=Path, metavar="配置目录",
        help="会话保存目录，也可设置 BROWSER_PILOT_PROFILE",
    )
    session_save.add_argument(
        "--headless", action="store_true",
        help="隐藏浏览器（适用于网页登录页会自动完成登录的场景）",
    )

    session_export = session_commands.add_parser(
        "export", help="手动登录后导出 Playwright 状态 JSON 文件"
    )
    session_export.add_argument(
        "path", type=Path, metavar="文件路径", help="状态 JSON 文件保存位置"
    )
    session_export.add_argument(
        "--url", metavar="网页地址", help="打开指定网页；省略时可在浏览器中自行导航"
    )
    session_export.add_argument(
        "--headless", action="store_true",
        help="隐藏浏览器（适用于网页登录页会自动完成登录的场景）",
    )

    session_list = session_commands.add_parser(
        "list", help="列出已保存的会话及最后更新时间"
    )
    session_list.add_argument(
        "--profile", type=Path, metavar="配置目录",
        help="会话所在目录，也可设置 BROWSER_PILOT_PROFILE",
    )

    session_load = session_commands.add_parser(
        "load", help="在浏览器中加载已保存的会话"
    )
    session_load.add_argument("name", metavar="名称", help="要加载的会话名称")
    session_load.add_argument(
        "--url", metavar="网页地址", help="加载会话后打开指定网页"
    )
    session_load.add_argument(
        "--profile", type=Path, metavar="配置目录",
        help="会话所在目录，也可设置 BROWSER_PILOT_PROFILE",
    )
    session_load.add_argument(
        "--headless", action="store_true", help="隐藏浏览器并在网页加载后返回（需提供 --url）"
    )

    session_delete = session_commands.add_parser(
        "delete", help="删除已保存的会话"
    )
    session_delete.add_argument("name", metavar="名称", help="要删除的会话名称")
    session_delete.add_argument(
        "--profile", type=Path, metavar="配置目录",
        help="会话所在目录，也可设置 BROWSER_PILOT_PROFILE",
    )

    download_links = commands.add_parser(
        "download-links", help="预览并下载网页中的文件链接"
    )
    download_links.add_argument("url", help="包含文件链接的网页地址")
    download_links.add_argument(
        "--out", type=Path, default=Path("downloads"), help="下载文件保存目录"
    )
    download_links.add_argument(
        "--profile",
        type=Path,
        help="持久化 Chromium 用户配置目录（可与其他浏览器命令共用）",
    )
    download_links.add_argument(
        "--name", "--filename", dest="name_filter", help="仅保留链接文字或文件名包含此内容的文件"
    )
    download_links.add_argument(
        "--type", dest="type_filter", help="按文件扩展名筛选，例如 pdf 或 csv"
    )
    download_links.add_argument(
        "--select", help="下载指定编号的链接，例如 1,3；省略时进入交互选择"
    )
    download_links.add_argument(
        "--preview", action="store_true", help="仅显示匹配的链接，不执行下载"
    )
    download_links.add_argument(
        "--headed", action="store_true", help="显示 Chromium 窗口，可用于登录"
    )

    check_links = commands.add_parser(
        "check-links",
        help="检查指定网页中的链接并生成 HTML 与 CSV 修复清单",
        description=(
            "使用持久化 Chromium 会话读取指定网页渲染后的链接，检查失效、登录要求、访问限制、网络不可达及页面锚点。"
            "仅检查明确提供的来源页面，不递归扩展为全站爬取。"
        ),
        epilog=(
            "示例：browser-pilot check-links https://example.com/guide "
            "--profile ~/.local/share/browser-pilot/chromium-profile --launch\n"
            "也可用 --urls-file urls.txt 从 UTF-8 文本文件读取来源页面。"
        ),
    )
    check_links.add_argument(
        "urls", nargs="*", metavar="网址", help="要检查的网页地址，可提供多个"
    )
    check_links.add_argument(
        "--urls-file", type=Path, metavar="文件",
        help="逐行列出要检查的网页地址；空行和 # 注释会被忽略",
    )
    check_links.add_argument(
        "--out", type=Path, default=Path("results/link-check"), metavar="目录",
        help="HTML 报告和 CSV 清单输出目录（默认：results/link-check）",
    )
    check_links.add_argument(
        "--profile", type=Path, metavar="目录",
        help="复用持久化 Chromium 登录配置目录；也可设置 BROWSER_PILOT_PROFILE",
    )
    check_links.add_argument(
        "--timeout", type=_positive_int, default=10_000, metavar="毫秒",
        help="每个链接请求的最长等待时间（默认：10000）",
    )
    check_links.add_argument(
        "--headed", action="store_true", help="显示 Chromium 检查窗口，沿用已保存的登录状态"
    )
    check_links.add_argument(
        "--launch", action="store_true", help="完成后在浏览器中打开 HTML 报告"
    )

    audit_urls = commands.add_parser(
        "audit-urls",
        help="批量检查网址、显示加载耗时并导出 CSV",
        description=(
            "使用持久化 Chromium 会话逐项访问网址，记录 HTTP 结果、最终网址、页面标题和失败原因。"
            "逐项显示页面加载耗时；不会递归访问页面中的其他链接。"
        ),
        epilog=(
            "示例：browser-pilot audit-urls https://example.com https://example.org\n"
            "  --csv results/url-audit.csv --profile ./browser-profile\n"
            "也可用 --urls-file urls.txt 从 UTF-8 文本文件读取网址。"
        ),
    )
    audit_urls.add_argument(
        "urls", nargs="*", metavar="网址", help="要逐项检查的网址，可提供多个"
    )
    audit_urls.add_argument(
        "--urls-file", type=Path, metavar="文件",
        help="逐行列出要检查的网址；空行和 # 注释会被忽略",
    )
    audit_urls.add_argument(
        "--csv", type=Path, default=Path("results/url-audit.csv"), metavar="文件",
        help="CSV 结果文件路径（默认：results/url-audit.csv）",
    )
    audit_urls.add_argument(
        "--profile", type=Path, metavar="目录",
        help="复用持久化 Chromium 登录配置目录；也可设置 BROWSER_PILOT_PROFILE",
    )
    audit_urls.add_argument(
        "--timeout", type=_positive_int, default=10_000, metavar="毫秒",
        help="每个网址的最长等待时间（默认：10000）",
    )
    audit_urls.add_argument(
        "--headed", action="store_true", help="显示 Chromium 检查窗口，沿用已保存的登录状态"
    )

    accessibility_review = commands.add_parser(
        "accessibility-review",
        aliases=["accessibility-report"],
        help="检查网页可访问性并生成报告（推荐使用 accessibility-report）",
        description=(
            "使用持久化 Chromium 会话检查当前网页的常见可访问性问题，"
            "标出严重程度、元素和定位选择器，并生成可分享的检查结果。"
        ),
        epilog=(
            "示例：browser-pilot accessibility-report https://example.com "
            "--out results/accessibility-review.html --severity 严重\n"
            "旧命令 accessibility-review 仍可使用。使用 --out report.json 导出 JSON；"
            "默认 HTML 报告还会生成 CSV 清单。"
        ),
    )
    accessibility_review.add_argument("url", metavar="网页地址", help="要检查的网页地址")
    accessibility_review.add_argument(
        "--out", type=Path, default=Path("results/accessibility-review.html"),
        metavar="报告路径", help="HTML 报告路径（同时生成 CSV），或以 .json 结尾的 JSON 文件路径",
    )
    accessibility_review.add_argument(
        "--severity",
        choices=(
            "all", "critical", "serious", "moderate", "minor",
            "紧急", "严重", "警告", "提示",
        ),
        default="all",
        metavar="级别",
        help=(
            "仅显示指定级别的问题；可选 all、critical、serious、moderate、minor、"
            "紧急、严重、警告或提示（默认：all）"
        ),
    )
    accessibility_review.add_argument(
        "--profile", type=Path, metavar="配置目录",
        help="复用持久化 Chromium 登录配置目录；也可设置 BROWSER_PILOT_PROFILE",
    )
    accessibility_review.add_argument(
        "--timeout", type=_positive_int, default=10_000, metavar="毫秒",
        help="等待网页加载的最长时间（默认：10000）",
    )
    accessibility_review.add_argument(
        "--headed", action="store_true", help="显示 Chromium 窗口，沿用已保存的登录状态",
    )
    accessibility_review.add_argument(
        "--launch", action="store_true", help="完成后在浏览器中打开 HTML 报告",
    )

    downloads = commands.add_parser(
        "downloads", help="使用浏览器会话预览并保存网页文件"
    )
    downloads.add_argument("url", help="包含可下载文件链接的网页地址")
    downloads.add_argument(
        "--out", type=Path, default=Path("downloads"), help="下载文件和清单保存目录"
    )
    downloads.add_argument(
        "--profile", type=Path,
        help="持久化 Chromium 配置目录（可与其他浏览器命令共用）",
    )
    download_choice = downloads.add_mutually_exclusive_group()
    download_choice.add_argument(
        "--select", help="下载指定编号的链接，例如 1,3；省略时进入交互选择"
    )
    download_choice.add_argument(
        "--pattern", help="仅下载符合 glob 模式的文件名，例如 '*invoice*.pdf'"
    )
    downloads.add_argument(
        "--preview", action="store_true", help="仅显示匹配的链接，不执行下载"
    )
    downloads.add_argument(
        "--headed", action="store_true", help="显示 Chromium 窗口，以便登录"
    )

    screenshots = commands.add_parser(
        "screenshots", help="为网址清单拍摄桌面和手机全页截图并生成离线画廊"
    )
    screenshots.add_argument("urls", type=Path, help="逐行列出网页地址的 UTF-8 文本文件")
    screenshots.add_argument(
        "--out", type=Path, default=Path("results/gallery"), help="画廊和截图输出目录"
    )
    screenshots.add_argument(
        "--desktop", type=_parse_viewport, default=(1440, 900), metavar="宽x高",
        help="桌面视口尺寸（默认：1440x900）",
    )
    screenshots.add_argument(
        "--mobile", type=_parse_viewport, default=(390, 844), metavar="宽x高",
        help="手机视口尺寸（默认：390x844）",
    )
    screenshots.add_argument(
        "--timeout", type=_positive_int, default=30_000, metavar="毫秒",
        help="每个页面的最长加载和截图时间（默认：30000）",
    )
    screenshots.add_argument(
        "--profile", type=Path, help="持久化 Chromium 配置目录，也可设置 BROWSER_PILOT_PROFILE"
    )
    screenshots.add_argument(
        "--headed", action="store_true", help="显示 Chromium 窗口，以便登录"
    )
    screenshots.add_argument(
        "--launch", action="store_true", help="在浏览器中打开生成的离线画廊"
    )
    previews = commands.add_parser(
        "responsive-previews",
        help="从网址或网址文件采集多种视口截图并生成离线预览册",
        description=(
            "输入单个网页地址或网址清单，采集预设或自定义视口的整页、首屏截图，"
            "并生成可离线切换页面的预览册。"
        ),
        epilog=(
            "直接采集示例 browser-pilot responsive-previews https://example.com --launch\n"
            "文件清单示例 browser-pilot responsive-previews urls.txt --viewport 小屏=360x640"
        ),
    )
    previews.add_argument(
        "urls", metavar="网址或文件",
        help="单个 http:// 或 https:// 网页地址，或逐行列出网址的 UTF-8 文件（支持空行和 # 注释）",
    )
    previews.add_argument(
        "--out", type=Path, default=Path("results/responsive-previews"), metavar="目录",
        help="预览册、PNG 原图和采集清单输出目录（默认：results/responsive-previews）",
    )
    previews.add_argument(
        "--preset", action="append", choices=("mobile", "tablet", "desktop"),
        help="选择预设，可重复提供；默认全部：手机 390x844、平板 820x1180、桌面 1440x900",
    )
    previews.add_argument(
        "--viewport", action="append", metavar="名称=宽x高",
        help="自定义视口，可重复提供；单独使用时替代默认预设，例如 笔记本=1280x800",
    )
    capture_mode = previews.add_mutually_exclusive_group()
    capture_mode.add_argument(
        "--full-page", dest="full_page", action="store_true", default=True,
        help="拍摄整个网页（默认）",
    )
    capture_mode.add_argument(
        "--first-screen", dest="full_page", action="store_false", help="仅拍摄视口内的首屏内容"
    )
    previews.add_argument(
        "--timeout", type=_positive_int, default=30_000, metavar="毫秒",
        help="每次页面加载或截图的时限（默认：30000）",
    )
    previews.add_argument(
        "--profile", type=Path, metavar="目录",
        help="复用持久化 Chromium 配置目录，也可设置 BROWSER_PILOT_PROFILE",
    )
    previews.add_argument("--headed", action="store_true", help="显示 Chromium 窗口")
    previews.add_argument("--launch", action="store_true", help="在浏览器中打开生成的离线预览册")

    evidence_capture = commands.add_parser(
        "evidence-capture",
        help="批量截取网页并生成 PDF 或 HTML 证据包",
        description=(
            "逐个打开一个或多个网址，读取页面标题和采集时间，并保存网页截图。"
            "默认截取完整网页，也可指定 CSS 选择器截取页面元素。"
        ),
        epilog=(
            "示例：browser-pilot evidence-capture https://example.com https://example.org "
            "--out results/evidence --format pdf\n"
            "示例：browser-pilot evidence-capture https://example.com "
            "--selector '#article' --format html"
        ),
    )
    evidence_capture.add_argument(
        "urls", nargs="+", metavar="网址", help="一个或多个网页地址"
    )
    evidence_capture.add_argument(
        "--selector", metavar="CSS选择器", help="截取匹配元素；省略时截取完整网页"
    )
    evidence_capture.add_argument(
        "--out", type=Path, default=Path("results/evidence-capture"), metavar="目录",
        help="证据包输出目录（默认：results/evidence-capture）",
    )
    evidence_capture.add_argument(
        "--format", choices=("pdf", "html"), default="pdf", metavar="格式",
        help="导出格式；PDF 模式同时生成可浏览的 HTML 结果页（默认：pdf）",
    )
    evidence_capture.add_argument(
        "--timeout", type=_positive_int, default=30_000, metavar="毫秒",
        help="每个页面的最长加载和截图时间（默认：30000）",
    )
    evidence_capture.add_argument(
        "--profile", type=Path, metavar="目录",
        help="复用持久化 Chromium 登录配置目录",
    )
    evidence_capture.add_argument("--headed", action="store_true", help="显示 Chromium 窗口")
    evidence_capture.add_argument(
        "--launch", action="store_true", help="在浏览器中打开 HTML 结果页"
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        if args.command == "bookmark":
            return _run_session_bookmark(args)
        if args.command == "session":
            return _run_saved_session(args)
        if args.command == "recipe":
            return _run_named_recipe_command(args)
        if args.command == "form-template":
            return form_templates_cli.run(args)
        if args.command == "run":
            result = run_recipe(
                args.recipe,
                url=args.url,
                out=args.out,
                headed=args.headed or args.review,
                review=args.review,
                session=args.session,
                storage_state_file=args.storage_state,
                profile=args.profile,
                rerun_command=_current_rerun_command(),
                page_change_report_dir=args.page_change_report_dir,
            )
        elif args.command == "extract":
            output_file = args.out.expanduser().resolve()
            result = run_recipe(
                args.recipe,
                url=args.url or _local_recipe_url(args.recipe),
                out=output_file.parent,
                headed=args.headed,
                output_file=output_file,
                session=args.session,
                storage_state_file=args.storage_state,
                profile=args.profile,
                rerun_command=_current_rerun_command(),
            )
        elif args.command == "edit":
            from .table_editor import create_table_recipe

            recipe_path = create_table_recipe(
                args.url,
                args.out,
                output_format=args.format,
                headed=not args.headless,
            )
            print(f"Saved recipe to {recipe_path}")
            return 0
        elif args.command == "visual-baseline":
            from .visual_compare.command import save_visual_baseline

            save_visual_baseline(
                args.url,
                out=args.out,
                desktop=args.desktop,
                mobile=args.mobile,
                full_page=args.full_page,
                timeout=args.timeout,
                profile=args.profile,
                headed=args.headed,
                update=args.update,
            )
            print(f"视觉基线已保存：{args.out.expanduser().resolve()}")
            return 0
        elif args.command == "visual-compare":
            from .visual_compare.command import run_visual_compare

            result = run_visual_compare(
                args.baseline,
                out=args.out,
                url=args.url,
                profile=args.profile,
                headed=args.headed,
                timeout=args.timeout,
            )
            report = Path(result["report"]).expanduser().resolve()
            print(f"视觉对比报告：{report}")
            if args.launch:
                try:
                    opened = webbrowser.open(report.as_uri())
                except webbrowser.Error:
                    opened = False
                if not opened:
                    print(f"无法自动打开报告，请用浏览器打开：{report}")
            return 0
        elif args.command == "screenshot-compare":
            from .screenshot_compare import capture_screenshot, compare_screenshots

            if args.screenshot_compare_command == "save":
                result = capture_screenshot(
                    args.url,
                    args.out,
                    info_path=args.info_out,
                    profile=args.profile,
                    headed=args.headed,
                    viewport=args.viewport,
                    full_page=not args.first_screen,
                    timeout=args.timeout,
                )
                print(f"网页截图已保存：{result['screenshot']}")
                print(f"页面信息已保存：{result['info']}")
                print(f"页面标题：{result['title'] or '（无标题）'}")
                print(f"最终网址：{result['url']}")
                print(f"截图尺寸：{result['dimensions'][0]}x{result['dimensions'][1]}")
                return 0

            if args.screenshot_compare_command == "urls":
                from .screenshot_compare import compare_urls

                result = compare_urls(
                    args.before_url,
                    args.after_url,
                    args.out,
                    profile=args.profile,
                    headed=args.headed,
                    viewport=args.viewport,
                    full_page=args.full_page,
                    timeout=args.timeout,
                )
                print(f"前一版本网页：{args.before_url}")
                print(f"后一版本网页：{args.after_url}")
            else:
                result = compare_screenshots(args.before, args.after, args.out)
            report = Path(result["report"]).expanduser().resolve()
            print(
                f"差异图：{Path(result['diff']).expanduser().resolve()}\n"
                f"并排图：{Path(result['side_by_side']).expanduser().resolve()}\n"
                f"对比报告：{report}\n"
                f"变化像素：{result['changed_pixels']:,} / {result['total_pixels']:,} "
                f"（{result['changed_percent']:.2f}%）"
            )
            if args.launch:
                try:
                    opened = webbrowser.open(report.as_uri())
                except webbrowser.Error:
                    opened = False
                if not opened:
                    print(f"无法自动打开报告，请用浏览器打开：{report}")
            return 0
        elif args.command == "annotated-capture":
            from .annotated_capture.command import run_annotated_capture

            if bool(args.url) == bool(args.edit):
                raise ValueError("请提供网页地址，或单独使用 --edit 指定已有原图")
            if args.edit and args.original:
                raise ValueError("使用 --edit 时不需要 --original；编辑来源本身就是原图")
            output = args.out.expanduser().resolve()
            original = (
                args.edit.expanduser().resolve()
                if args.edit
                else args.original.expanduser().resolve()
                if args.original
                else output.with_name(f"{output.stem}-原图.png")
            )
            result = run_annotated_capture(
                args.url,
                output_path=output,
                original_path=original,
                profile=args.profile,
                full_page=not args.first_screen,
                timeout=args.timeout,
                headed=not args.headless,
            )
            print(f"原始截图：{result['original']}")
            print(f"标注图片：{result['annotated']}")
            return 0
        elif args.command == "compare-pages":
            return _run_page_comparison(args)
        elif args.command == "responsive-previews":
            from .responsive_previews.command import run_responsive_previews

            result = run_responsive_previews(
                args.urls,
                out=args.out,
                presets=args.preset,
                custom_viewports=args.viewport,
                full_page=args.full_page,
                timeout=args.timeout,
                profile=args.profile,
                headed=args.headed,
            )
            if args.launch:
                try:
                    opened = webbrowser.open(result["report"].as_uri())
                except webbrowser.Error:
                    opened = False
                if not opened:
                    print(f"无法自动打开预览册，请用浏览器打开：{result['report']}")
            return 1 if result["failures"] else 0
        elif args.command == "evidence-capture":
            from .evidence_capture.command import capture_pages
            from .evidence_capture.report import (
                export_evidence_pdf,
                render_evidence_report,
            )

            output = args.out.expanduser().resolve()
            pages = capture_pages(
                args.urls,
                output_dir=output / "images",
                selector=args.selector,
                timeout=args.timeout,
                profile=args.profile,
                headed=args.headed,
            )
            html_report = render_evidence_report(pages, output / "evidence.html")
            print(f"HTML 结果页：{html_report}")
            if args.format == "pdf":
                pdf_report = export_evidence_pdf(html_report, output / "evidence.pdf")
                print(f"PDF 证据包：{pdf_report}")
            failures = sum(1 for page in pages if not page.get("ok"))
            successful = len(pages) - failures
            print(f"采集完成：成功 {successful} 个，失败 {failures} 个。")
            if args.launch:
                try:
                    opened = webbrowser.open(html_report.as_uri())
                except webbrowser.Error:
                    opened = False
                if not opened:
                    print(f"无法自动打开结果页，请用浏览器打开：{html_report}")
            return 1 if failures else 0
        elif args.command == "screenshots":
            from .screenshot_gallery.command import run_screenshots

            result = run_screenshots(
                args.urls,
                out=args.out,
                desktop=args.desktop,
                mobile=args.mobile,
                timeout=args.timeout,
                profile=args.profile,
                headed=args.headed,
            )
            print(
                f"已保存 {result['screenshots']} 张截图，"
                f"{result['failures']} 次拍摄失败。"
            )
            print(f"离线画廊：{result['report']}")
            for failure in result["failed_items"]:
                print(
                    f"拍摄失败（{failure['viewport']}）："
                    f"{failure['url']} — {failure['error']}",
                    file=sys.stderr,
                )
            if args.launch:
                try:
                    opened = webbrowser.open(result["report"].as_uri())
                except webbrowser.Error:
                    opened = False
                if not opened:
                    print(f"无法自动打开画廊，请用浏览器打开：{result['report']}")
            return 1 if result["failures"] else 0
        elif args.command == "read-pack":
            from .reading_pack.command import run_read_pack

            result = run_read_pack(
                args.urls,
                urls_file=args.urls_file,
                selector=args.selector,
                out=args.out,
                timeout=args.timeout,
                profile=args.profile,
                headed=args.headed,
            )
            print(f"离线阅读目录：{result['index']}")
            print(f"已保存 {result['successes']} 篇，失败 {result['failures']} 项。")
            for failure in result["failed_items"]:
                print(f"采集失败：{failure['url']} — {failure['error']}", file=sys.stderr)
            return 1 if result["failures"] else 0
        elif args.command == "inspect-form":
            from .form_fill.command import inspect_form

            result = inspect_form(
                args.url,
                values_path=args.output,
                headed=args.headed,
                profile=args.profile,
            )
            for field in result["fields"]:
                option_list = ", ".join(
                    option["label"] or option["value"] for option in field["options"]
                )
                description = f"{field['key']} ({field['type']})"
                if option_list:
                    description += f" — {option_list}"
                print(description)
            print(f"Values template: {result['template']}")
            return 0
        elif args.command == "form-map":
            from .form_map.command import run_form_map

            result = run_form_map(
                args.url,
                out=args.out,
                locate=args.locate,
                interactive=args.interactive,
                headed=args.headed,
                profile=args.profile,
                cdp_url=args.cdp_url,
            )
            print(f"页面标题：{result['title']}")
            print(f"字段数量：{len(result['fields'])}")
            for field in result["fields"]:
                label = field["label"] or "（未命名字段）"
                required = "必填" if field["required"] else "选填"
                position = field["position"]
                print(
                    f"{field['id']}  {label}  {field['type']}  {required}  "
                    f"位置 ({position['x']}, {position['y']})"
                )
            if result.get("located"):
                field = next(
                    field for field in result["fields"]
                    if field["id"] == result["located"]["id"]
                )
                print(f"已定位：{field['id']} {field['label']}")
            print(f"字段清单：{result['output']}")
            return 0
        elif args.command == "form-json":
            from .form_json_export.command import run_form_json_export

            result = run_form_json_export(
                args.url,
                out=args.out,
                headed=args.headed,
                profile=args.profile,
            )
            print(f"表单 JSON 已写入：{args.out.expanduser().resolve()}")
            print(f"字段数量：{len(result['fields'])}")
            return 0
        elif args.command == "fill-form":
            from .form_fill.command import run_reviewable_form_fill

            def print_plan(plan: dict[str, object]) -> None:
                matched = plan["matched"]
                values = plan["values"]
                print("Proposed mapping:")
                if isinstance(matched, dict):
                    for source, destination in matched.items():
                        value = values.get(source) if isinstance(values, dict) else ""
                        print(f"  {source} → {destination}: {value}")
                if not matched:
                    print("  none")
                unmatched = plan["unmatched"]
                if unmatched:
                    print("Unmatched values:")
                    for field in unmatched:
                        print(f"  {field}")
                ambiguous = plan["ambiguous"]
                if isinstance(ambiguous, dict):
                    for field, candidates in ambiguous.items():
                        print(f"Ambiguous value {field!r}. Select one key from the template:")
                        for candidate in candidates:
                            print(f"  {candidate}")

            def select_field(source: str, candidates: list[str]) -> str | None:
                print(f"Select a field for {source!r} or press Enter to leave it unmatched:")
                for index, candidate in enumerate(candidates, start=1):
                    print(f"  {index}. {candidate}")
                try:
                    choice = input("Field number or exact key: ").strip()
                except EOFError:
                    return None
                if choice.isdigit() and 1 <= int(choice) <= len(candidates):
                    return candidates[int(choice) - 1]
                return next(
                    (candidate for candidate in candidates if candidate.casefold() == choice.casefold()),
                    None,
                )

            result = run_reviewable_form_fill(
                args.url,
                args.values,
                out=args.out,
                profile=args.profile,
                on_plan=print_plan,
                on_field_selection=select_field,
            )
            print(f"Screenshot: {result['screenshot']}")
            print("Form was not submitted. Review it in Chromium and submit manually if desired.")
            return 0
        elif args.command == "form-fill":
            from .form_fill.command import run_form_fill

            def print_review(result: dict[str, object]) -> None:
                matched = result["matched"]
                values = result["values"]
                if isinstance(matched, dict):
                    for field, label in matched.items():
                        value = values.get(field) if isinstance(values, dict) else ""
                        print(f"Matched {field} ({label}): {value}")
                    if not matched:
                        print("Matched fields: none")
                else:
                    for field in matched:
                        print(f"Matched {field}")

                unmatched = result["unmatched"]
                if unmatched:
                    fields = ", ".join(str(field) for field in unmatched)
                    print(f"Unmatched fields: {fields}")
                else:
                    print("Unmatched fields: none")
                print(f"Screenshot: {result['screenshot']}", flush=True)

            result = run_form_fill(
                args.data,
                args.url,
                args.out,
                headed=args.headed,
                submit=args.submit,
                pause=not args.submit,
                on_review=print_review,
            )
            if result["submitted"]:
                print("Form submitted.")
            else:
                print("Form was not submitted.")
            return 0
        elif args.command == "form-fill-batch":
            from .form_fill.command import preview_form_fill_csv, run_form_fill_csv

            mapping = _load_form_mapping(args.mapping)
            preview = preview_form_fill_csv(args.csv, mapping=mapping)
            print(f"数据预览：共 {preview['row_count']} 行")
            for source, destination in preview["mapping"].items():
                print(f"  {source} → {destination}")
            for row in preview["rows"]:
                values = ", ".join(
                    f"{field}={value!r}"
                    for field, value in row["mapped_values"].items()
                )
                print(f"第 {row['row']} 行：{values}")

            if not args.execute:
                print("仅完成预览，未提交。确认内容后添加 --execute 执行。")
                return 0

            def print_batch_row(row: dict[str, object]) -> None:
                status = str(row["status"])
                status_text = "已提交" if status == "submitted" else "失败"
                print(
                    f"第 {row['row']} 行：{status_text}（{status}）", end=""
                )
                if row.get("feedback"):
                    print(f"，网页反馈：{row['feedback']}", end="")
                if row.get("error"):
                    print(f"，错误：{row['error']}", end="")
                print(flush=True)

            result = run_form_fill_csv(
                args.url,
                args.csv,
                out=args.out,
                mapping=mapping,
                headed=args.headed,
                profile=args.profile,
                on_row=print_batch_row,
            )
            print(f"行级结果报告：{result['report']}")
            return 1 if any(row["status"] == "failed" for row in result["rows"]) else 0
        elif args.command == "table-export":
            if args.table_selector and args.table_index is not None:
                raise ValueError("--table-selector 与 --table-index 不能同时使用")
            if args.cdp_url:
                if args.url:
                    raise ValueError("使用 --cdp-url 时不能再指定网页地址")
                if args.next_selector or args.max_pages != 1:
                    raise ValueError("连接当前页面时只导出已加载数据，不支持翻页选项")
                from .table_export.command import run_table_export_from_cdp

                result = run_table_export_from_cdp(
                    args.cdp_url,
                    args.out,
                    selector=args.table_selector,
                    table_index=args.table_index,
                )
            else:
                if not args.url:
                    raise ValueError("请指定网页地址，或使用 --cdp-url 连接当前页面")
                from .table_export.command import run_table_export

                result = run_table_export(
                    args.url,
                    args.out,
                    selector=args.table_selector,
                    table_index=args.table_index,
                    next_selector=args.next_selector,
                    max_pages=args.max_pages,
                    headed=args.headed,
                    profile=args.profile,
                )
            complete = result["complete"]
            status = "采集完成" if complete else "采集未完成（部分结果）"
            print(f"{status}：共 {result['pages']} 页、{result['rows']} 行。")
            print("来源网址：" + "、".join(result["source_urls"]))
            print(f"CSV 文件：{result['output']}")
            print(f"采集说明：{result['summary']}")
            print(f"停止原因：{result['stop_reason']}")
            return 0 if complete else 1
        elif args.command == "page-export":
            from .page_export.command import run_page_export

            result = run_page_export(
                args.url,
                args.out,
                timeout=args.timeout,
                profile=args.profile,
                headed=args.headed,
                landscape=args.landscape,
                print_background=args.print_background,
            )
            print(f"页面标题：{result['title']}")
            print(f"来源网址：{result['url']}")
            print(f"PDF 阅读稿：{result['output']}")
            return 0
        elif args.command == "page-snapshot":
            from .page_snapshot import run_page_snapshot

            result = run_page_snapshot(
                args.url,
                args.out,
                report=args.report,
                timeout=args.timeout,
                profile=args.profile,
                headed=args.headed,
            )
            print(f"网页截图：{result['output']}")
            print(f"页面报告：{result['report']}")
            print(f"页面标题：{result['title']}")
            print(f"最终网址：{result['url']}")
            print(f"加载结果：{result['load_result']}")
            return 0 if result["ok"] else 1
        elif args.command == "console-errors":
            from .browser_console_error_report import run_browser_console_error_report

            result = run_browser_console_error_report(
                args.url,
                args.out,
                timeout=args.timeout,
                headed=args.headed,
                profile=args.profile,
            )
            counts = result["counts"]
            print(
                f"检查完成：控制台错误 {counts['console']} 条，"
                f"页面异常 {counts['pageerror']} 条，"
                f"HTTP 失败响应 {counts['http']} 条，"
                f"请求失败 {counts['requestfailed']} 条。"
            )
            print(f"Markdown 报告：{result['output']}")
            return 0
        elif args.command == "page-screenshots":
            from .page_screenshots.command import capture_url_file

            pages = capture_url_file(
                args.urls_file,
                args.out,
                timeout=args.timeout,
                profile=args.profile,
                headed=args.headed,
            )
            for page in pages:
                if page.get("ok"):
                    print(
                        f"成功: {page['url']} -> {page['screenshot_path']}"
                    )
                else:
                    message = f"失败: {page.get('url', '')} — {page.get('error') or '未知原因'}"
                    if page.get("detail"):
                        message += f"；详情：{page['detail']}"
                    print(message)
            return 1 if any(not page.get("ok") for page in pages) else 0
        elif args.command == "page-pdfs":
            from .page_pdfs.command import export_url_file

            pages = export_url_file(
                args.urls_file,
                args.out,
                timeout=args.timeout,
                profile=args.profile,
                headed=args.headed,
            )
            for page in pages:
                if page["ok"]:
                    print(f"成功: {page['url']} -> {page['output']}")
                else:
                    print(f"失败: {page['url']} — {page['error']}")
            return 1 if any(not page["ok"] for page in pages) else 0
        elif args.command == "tables":
            if args.table_selector and args.table_index is not None:
                raise ValueError("--table-selector 与 --table-index 不能同时使用")
            from .table_export.command import run_table_export

            result = run_table_export(
                args.url,
                args.out,
                selector=args.table_selector,
                table_index=args.table_index,
                next_selector=args.next_selector,
                max_pages=args.pages,
                headed=args.headed,
                profile=args.profile,
            )
            complete = result["complete"]
            status = "采集完成" if complete else "采集未完成（部分结果）"
            print(f"{status}：共 {result['pages']} 页、{result['rows']} 行。")
            print("来源网址：" + "、".join(result["source_urls"]))
            print(f"CSV 文件：{result['output']}")
            print(f"采集说明：{result['summary']}")
            print(f"停止原因：{result['stop_reason']}")
            return 0 if complete else 1
        elif args.command == "record":
            from .recorder.session import capture_session

            result = capture_session(
                args.url,
                args.output,
                headed=not args.headless,
                stop_after=args.stop_after,
                profile=args.profile,
            )
            print(f"已保存任务：{result['recipe']}")
            print("录制步骤：")
            for index, action in enumerate(result["actions"], start=1):
                print(f"  {index}. {action['description']}")
            recipe_path = shlex.quote(str(args.output))
            print(f"重放命令：browser-pilot run {recipe_path} --out results")
            return 0
        elif args.command in {"watch", "网页监控"}:
            return _run_page_watch(args)
        elif args.command == "downloads":
            from .download_collector.command import run_downloads

            result = run_downloads(
                args.url,
                out=args.out,
                profile=args.profile,
                selection=args.select,
                filename_pattern=args.pattern,
                preview=args.preview,
                headed=args.headed,
            )
            return 1 if result["failed"] else 0
        elif args.command == "download-links":
            from .linked_downloads.command import run_linked_downloads

            result = run_linked_downloads(
                args.url,
                out=args.out,
                profile=args.profile,
                name_filter=args.name_filter,
                type_filter=args.type_filter,
                selection=args.select,
                preview=args.preview,
                headed=args.headed,
            )
            return 1 if result["failed"] else 0
        elif args.command == "check-links":
            from .link_check.command import run_link_check

            urls = list(args.urls)
            if args.urls_file:
                try:
                    urls.extend(
                        line.strip()
                        for line in args.urls_file.expanduser().read_text(encoding="utf-8").splitlines()
                        if line.strip() and not line.lstrip().startswith("#")
                    )
                except OSError as exc:
                    raise FileNotFoundError(
                        f"无法读取网址清单 {args.urls_file}: {exc}"
                    ) from exc
            if not urls:
                raise ValueError("请在命令后提供一个或多个网址，或使用 --urls-file 指定网址清单")

            output_dir = args.out.expanduser().resolve()
            output_dir.mkdir(parents=True, exist_ok=True)
            result = run_link_check(
                urls,
                output_dir / "report.html",
                headed=args.headed,
                profile=args.profile,
                timeout_ms=args.timeout,
                on_progress=lambda message: print(
                    message
                    if message.startswith("正在读取来源页面：")
                    else f"正在检查目标：{message}",
                    flush=True,
                ),
            )
            print(f"检查完成：来源页面 {result['source_pages']} 个，链接 {result['links_checked']} 条。")
            print(f"需处理项目：{result['issues']} 条")
            if result["counts"]:
                print(
                    "状态统计："
                    + "，".join(
                        f"{status} {count} 条"
                        for status, count in result["counts"].items()
                    )
                )
            print(f"HTML 报告：{result['html']}")
            print(f"CSV 清单：{result['csv']}")
            if args.launch:
                try:
                    opened = webbrowser.open(Path(result["html"]).resolve().as_uri())
                except webbrowser.Error:
                    opened = False
                if not opened:
                    print(f"无法自动打开报告，请用浏览器打开：{result['html']}")
            return 0
        elif args.command == "audit-urls":
            from .url_audit import run_url_audit

            urls = list(args.urls)
            if args.urls_file:
                try:
                    urls.extend(
                        line.strip()
                        for line in args.urls_file.expanduser().read_text(encoding="utf-8").splitlines()
                        if line.strip() and not line.lstrip().startswith("#")
                    )
                except OSError as exc:
                    raise FileNotFoundError(
                        f"无法读取网址清单 {args.urls_file}: {exc}"
                    ) from exc
            if not urls:
                raise ValueError("请提供一个或多个网址，或使用 --urls-file 指定网址清单")

            result = run_url_audit(
                urls,
                args.csv,
                headed=args.headed,
                profile=args.profile,
                timeout_ms=args.timeout,
            )
            for row in result["rows"]:
                details = [row["http_status"] and f"HTTP {row['http_status']}"]
                if row.get("duration_ms"):
                    details.append(f"加载耗时：{row['duration_ms']} 毫秒")
                if row["title"]:
                    details.append(f"标题：{row['title']}")
                if row["final_url"] and row["final_url"] != row["url"]:
                    details.append(f"最终网址：{row['final_url']}")
                if row["error"]:
                    details.append(f"失败原因：{row['error']}")
                suffix = "；".join(detail for detail in details if detail)
                print(f"[{row['status']}] {row['url']}" + (f"；{suffix}" if suffix else ""))
            failed = sum(row["status"] != "正常" for row in result["rows"])
            print(
                f"检查完成：{len(result['rows'])} 个网址，正常 {len(result['rows']) - failed} 个，失败 {failed} 个。"
            )
            print(f"CSV 报告：{result['csv']}")
            return 0
        elif args.command in {"accessibility-review", "accessibility-report"}:
            from .accessibility_review import run_accessibility_review

            result = run_accessibility_review(
                args.url,
                args.out,
                profile=args.profile,
                headed=args.headed,
                timeout_ms=args.timeout,
                severity=None if args.severity == "all" else args.severity,
            )
            print(f"检查完成：共定位问题 {result['issues']} 条。")
            counts = result["severity_counts"]
            print(
                "严重程度："
                f"紧急 {counts.get('critical', 0)} 条，"
                f"严重 {counts.get('serious', 0)} 条，"
                f"警告 {counts.get('moderate', 0)} 条，"
                f"提示 {counts.get('minor', 0)} 条"
            )
            print(f"检查页面：{result['source_url']}")
            if result.get("html"):
                print(f"HTML 报告：{result['html']}")
            if result.get("csv"):
                print(f"CSV 清单：{result['csv']}")
            if result.get("json"):
                print(f"JSON 结果：{result['json']}")
            if args.launch:
                if not result.get("html"):
                    print("使用 JSON 导出时不会生成 HTML 报告，因此无法打开报告。")
                else:
                    try:
                        opened = webbrowser.open(Path(result["html"]).resolve().as_uri())
                    except webbrowser.Error:
                        opened = False
                    if not opened:
                        print(f"无法自动打开报告，请用浏览器打开：{result['html']}")
            return 0
        else:
            from .demo import run_demo

            result = run_demo(headed=args.headed, out=args.out)
        if args.command in {"run", "extract"}:
            _print_recipe_run_summary(result)
        complete = _recipe_run_complete(result)
        status = "已完成" if complete else "未完成"
        partial_text = "" if complete else "（部分结果）"
        print(f"{status}配方 {result['recipe']}{partial_text}。执行报告：{result['report']}")
        for name, counts in result.get("extraction_counts", {}).items():
            print(
                f"从 {name} 提取 {counts['extracted']} 行，"
                f"跳过 {counts['skipped']} 行"
            )
        for artifact in result.get("artifacts", []):
            print(f"已保存：{artifact}")
        if args.command == "run" and args.page_change_report_dir is not None:
            _print_page_change_report_locations(args.page_change_report_dir)
        return 0 if complete else 1
    except (
        RecipeError,
        FileNotFoundError,
        KeyError,
        PlaywrightError,
        RuntimeError,
        ValueError,
        OSError,
    ) as exc:
        recipe_name = getattr(exc, "failure_recipe_name", None)
        if recipe_name is None:
            print(f"browser-pilot 错误：{exc}", file=sys.stderr)
        else:
            print(f"配方执行失败：{recipe_name}", file=sys.stderr)
            failed_step = getattr(exc, "failure_step", None)
            failed_action = getattr(exc, "failure_action", None)
            if failed_step is None:
                print("失败位置：启动或首步之前", file=sys.stderr)
            else:
                action_label = _failure_action_label(str(failed_action or ""))
                print(f"失败步骤：第 {failed_step} 步（{action_label}）", file=sys.stderr)
            print(
                f"失败目标：{getattr(exc, 'failure_target', None) or '（未识别）'}",
                file=sys.stderr,
            )
            print(f"原始错误：{exc}", file=sys.stderr)
        report_path = getattr(exc, "failure_report_path", None)
        if report_path is not None:
            print(f"失败现场报告：{report_path}", file=sys.stderr)
        elif recipe_name is not None:
            print("失败现场报告未能保存。", file=sys.stderr)
        screenshot_path = getattr(exc, "failure_screenshot_path", None)
        if screenshot_path is not None:
            print(f"失败现场截图：{screenshot_path}", file=sys.stderr)
        elif recipe_name is not None:
            print("失败现场截图未能保存；请查看报告中的说明。", file=sys.stderr)
        failure_run_id = getattr(exc, "failure_run_id", None)
        if failure_run_id is not None:
            print(f"运行记录 ID：{failure_run_id}", file=sys.stderr)
        failure_record_path = getattr(exc, "failure_record_path", None)
        if failure_record_path is not None:
            print(f"运行记录：{failure_record_path}", file=sys.stderr)
        page_change_report_dir = getattr(args, "page_change_report_dir", None)
        if page_change_report_dir is not None:
            report_dir = Path(page_change_report_dir).expanduser().resolve()
            print(f"页面变化报告目录：{report_dir}", file=sys.stderr)
            for filename, label in (
                ("report.md", "Markdown 报告"),
                ("report.json", "JSON 报告"),
                ("before.png", "改动前截图"),
                ("after.png", "改动后截图"),
            ):
                artifact = report_dir / filename
                if artifact.is_file():
                    print(f"{label}：{artifact}", file=sys.stderr)
        rerun_command = getattr(exc, "failure_rerun_command", None)
        if rerun_command is not None:
            print("可手动执行以下脱敏命令重试（不会自动执行）：", file=sys.stderr)
            print(rerun_command, file=sys.stderr)
        return 2


def _run_named_recipe_command(args: argparse.Namespace) -> int:
    from .recipe_recorder import RecipeStore, run_named_recipe

    if args.recipe_command == "history":
        from .run_history import RunHistoryStore

        history = RunHistoryStore(args.profile)
        if args.history_command == "list":
            records = history.list()
            if not records:
                print("当前浏览器配置中没有已保存的运行记录。")
                return 0
            for record in records:
                print(
                    f"{record.run_id} | {record.recipe} | {record.status} | "
                    f"{record.started_at} - {record.finished_at} | "
                    f"{record.step_count} 步 | {record.record_path}"
                )
            return 0

        if args.history_command == "show":
            record = history.get(args.run_id)
            if args.json:
                print(json.dumps(record, ensure_ascii=False, indent=2, default=str))
                return 0
            _print_run_history_detail(
                record, args.run_id, record_path=history.resolve(args.run_id)
            )
            return 0

        if args.history_command == "open":
            path = history.open(args.run_id).expanduser().resolve()
            try:
                opened = webbrowser.open(path.as_uri())
            except (OSError, webbrowser.Error):
                opened = False
            if opened:
                print(f"已打开运行记录：{path}")
            else:
                print(f"无法自动打开运行记录，请用浏览器打开：{path}")
            return 0

        raise ValueError(f"未知运行记录命令：{args.history_command}")

    store = RecipeStore(args.profile)
    if args.recipe_command == "list":
        recipes = store.list()
        if not recipes:
            print("当前浏览器配置中没有已保存的任务配方。")
            return 0
        for recipe in recipes:
            print(
                f"{recipe.name} | {recipe.step_count} 步 | "
                f"更新于 {recipe.updated_at.astimezone().strftime('%Y-%m-%d %H:%M:%S')}"
            )
        return 0

    if args.recipe_command == "record":
        from .recorder.session import capture_session

        path = store.path_for(args.name)
        captured = capture_session(
            args.url,
            path,
            headed=not args.headless,
            stop_after=args.stop_after,
            profile=args.profile,
            recipe_name=args.name,
        )
        recipe = store.get(args.name)
        saved = store.save(args.name, recipe)
        print(f"已保存任务配方：{saved.name}（{saved.step_count} 步）")
        print(f"配方文件：{saved.path}")
        for index, action in enumerate(captured["actions"], start=1):
            print(f"{index}. {action['description']}")
        return 0

    if args.recipe_command == "edit":
        recipe = store.get(args.name)
        _apply_recipe_edits(recipe, args.set)
        saved = store.save(args.name, recipe)
        print(f"已保存修改：{saved.name}（{saved.step_count} 步）")
        print(f"配方文件：{saved.path}")
        print("操作预览：")
        print(json.dumps(recipe["steps"], ensure_ascii=False, indent=2))
        return 0

    if args.recipe_command in {"show", "preview"}:
        recipe = store.get(args.name)
        print(f"任务配方：{recipe.get('name', args.name)}")
        print(json.dumps(recipe["steps"], ensure_ascii=False, indent=2))
        return 0

    if args.recipe_command == "script":
        from .recipe_recorder.script import (
            render_playwright_script,
            save_playwright_script,
        )

        recipe = store.get(args.name)
        if args.out is None:
            sys.stdout.write(render_playwright_script(recipe))
        else:
            path = save_playwright_script(recipe, args.out)
            print(f"已导出 Playwright 脚本：{path}")
        return 0

    if args.recipe_command == "delete":
        removed = store.delete(args.name)
        print(f"已删除任务配方：{removed.name}")
        return 0

    if args.recipe_command == "create":
        name, recipe, source_path = _build_recipe_from_args(args)
        saved = store.save(name, recipe)
        if args.output is not None:
            output_path = args.output.expanduser().resolve()
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(
                yaml.safe_dump(
                    {**recipe, "name": name},
                    allow_unicode=True,
                    default_flow_style=False,
                    sort_keys=False,
                    width=100,
                ),
                encoding="utf-8",
            )
        else:
            output_path = saved.path
        print(f"已创建任务配方：{saved.name}（{saved.step_count} 步）")
        print(f"配方文件：{output_path}")
        if source_path is not None:
            print(f"导入来源：{source_path}")
        return 0

    if args.recipe_command == "validate":
        recipe_path = _resolve_recipe_target(args.target, store)
        recipe = load_recipe(recipe_path)
        name = recipe.get("name") or recipe_path.stem
        print(f"配方有效：{name}（{len(recipe['steps'])} 步）")
        print(f"配方文件：{recipe_path}")
        return 0

    if args.recipe_command == "run":
        params = _parse_recipe_params(args.param)
        if (
            args.output_file is None
            and not args.review
            and args.page_change_report_dir is None
        ):
            result = run_named_recipe(
                args.name,
                profile=args.profile,
                url=args.url,
                params=params,
                out=args.out,
                headed=args.headed,
                session=args.session,
                storage_state_file=args.storage_state,
                rerun_command=_current_rerun_command(),
            )
        else:
            result = run_recipe(
                store.resolve(args.name),
                url=args.url,
                params=params,
                out=args.out,
                headed=args.headed or args.review,
                review=args.review,
                output_file=args.output_file,
                output_sidecars=args.output_file is None,
                session=args.session,
                storage_state_file=args.storage_state,
                profile=args.profile,
                rerun_command=_current_rerun_command(),
                page_change_report_dir=args.page_change_report_dir,
            )
        _print_recipe_run_summary(result)
        _print_named_recipe_result(result)
        if args.page_change_report_dir is not None:
            _print_page_change_report_locations(args.page_change_report_dir)
        return 0 if _recipe_run_complete(result) else 1

    if args.recipe_command == "replay":
        recipe_path = _resolve_recipe_target(args.target, store)
        result = run_recipe(
            recipe_path,
            url=args.url,
            params=_parse_recipe_params(args.param),
            out=args.out,
            headed=args.headed or args.review,
            review=args.review,
            output_file=args.output_file,
            output_sidecars=False,
            session=args.session,
            storage_state_file=args.storage_state,
            profile=args.profile,
            rerun_command=_current_rerun_command(),
            page_change_report_dir=args.page_change_report_dir,
        )
        _print_recipe_run_summary(result)
        _print_named_recipe_result(result)
        if args.page_change_report_dir is not None:
            _print_page_change_report_locations(args.page_change_report_dir)
        return 0 if _recipe_run_complete(result) else 1

    raise ValueError(f"未知配方命令：{args.recipe_command}")


def _build_recipe_from_args(
    args: argparse.Namespace,
) -> tuple[str, dict[str, object], Path | None]:
    positional = args.name
    source_path = args.source.expanduser().resolve() if args.source is not None else None

    if source_path is None and positional is not None:
        positional_path = Path(positional).expanduser()
        if positional_path.is_file() and positional_path.suffix.lower() in {".yaml", ".yml"}:
            source_path = positional_path.resolve()

    if source_path is not None:
        recipe = load_recipe(source_path)
        name = args.recipe_name or (
            positional if positional is not None and Path(positional).expanduser().resolve() != source_path
            else recipe.get("name") or source_path.stem
        )
        if args.recipe_name and positional and Path(positional).expanduser().resolve() != source_path:
            raise ValueError("导入 YAML 时只能通过位置参数或 --name 指定新配方名称")
        return str(name), recipe, source_path

    name = args.recipe_name or positional
    if not name:
        raise ValueError("创建配方需要指定名称")
    if args.recipe_name and positional:
        raise ValueError("请只使用位置参数或 --name 指定配方名称")

    steps: list[dict[str, object]] = []
    if args.url:
        steps.append({"navigate": {"url": args.url}})
    for selector in args.click:
        steps.append({"click": {"selector": selector}})
    for assignment in args.fill:
        selector, value = _parse_recipe_assignment(assignment, "fill")
        steps.append({"fill": {"selector": selector, "value": value}})
    for assignment in args.select:
        selector, value = _parse_recipe_assignment(assignment, "select")
        steps.append({"select": {"selector": selector, "value": value}})
    for selector in args.wait_for:
        steps.append({"wait-for": {"selector": selector}})
    for selector in args.extract:
        steps.append({"extract": {"selector": selector, "format": args.format}})
    if not steps:
        raise ValueError("创建配方至少需要指定 --url、--click、--fill、--select、--wait 或 --extract")
    return str(name), {"name": str(name), "steps": steps}, None


def _parse_recipe_assignment(value: str, action: str) -> tuple[str, str]:
    selector, separator, field_value = value.partition("=")
    if not separator or not selector.strip():
        raise ValueError(f"{action} 格式须为 选择器=值：{value}")
    return selector.strip(), field_value


def _resolve_recipe_target(target: str, store: object) -> Path:
    candidate = Path(target).expanduser()
    if candidate.is_file():
        return candidate.resolve()
    if candidate.suffix.lower() in {".yaml", ".yml"} or candidate.parent != Path("."):
        raise FileNotFoundError(f"找不到配方文件：{candidate}")
    return store.resolve(target)  # type: ignore[attr-defined]


def _print_recipe_run_summary(result: dict[str, object]) -> None:
    print("运行摘要：")
    print("状态：成功" if _recipe_run_complete(result) else "状态：未完成（部分结果）")
    print(f"任务配方：{result.get('recipe', '')}")

    step_results = result.get("step_results")
    if not isinstance(step_results, list):
        step_results = result.get("steps")
    step_count = len(step_results) if isinstance(step_results, list) else 0
    print(f"步骤：{step_count}/{step_count}")

    extraction_details = _recipe_run_extraction_details(result)
    total_extracted = sum(item[1] for item in extraction_details)
    print(f"提取数量：{total_extracted} 行")
    for name, extracted, skipped, pages_visited, stop_reason in extraction_details:
        skipped_text = f"（跳过 {skipped} 行）" if skipped is not None else ""
        pagination_text = ""
        if stop_reason is not None:
            pages_text = (
                f"实际访问 {pages_visited} 页"
                if pages_visited is not None
                else "实际访问页数：未提供"
            )
            pagination_text = f"，{pages_text}，停止原因：{stop_reason}"
        print(f"- {name}：{extracted} 行{skipped_text}{pagination_text}")

    _print_download_summary(result)

    report = result.get("report")
    if report:
        print(f"执行报告：{report}")
    run_id = result.get("run_id")
    if run_id:
        print(f"运行记录 ID：{run_id}")
    run_record = result.get("run_record") or result.get("record_path")
    if run_record:
        print(f"运行记录：{run_record}")

    screenshot = result.get("screenshot")
    artifacts = result.get("artifacts")
    artifact_paths = artifacts if isinstance(artifacts, list) else []
    if not screenshot:
        screenshot = next(
            (
                artifact
                for artifact in artifact_paths
                if str(artifact).lower().endswith(".png")
            ),
            None,
        )
    if screenshot:
        print(f"截图：{screenshot}")
    if artifact_paths:
        print("产物：")
        for artifact in artifact_paths:
            print(f"- {artifact}")


def _recipe_run_complete(result: dict[str, object]) -> bool:
    if result.get("complete") is False:
        return False
    extraction_stats = result.get("extraction_stats")
    if isinstance(extraction_stats, Mapping):
        return all(
            not isinstance(stats, Mapping) or stats.get("complete") is not False
            for stats in extraction_stats.values()
        )
    return True


def _recipe_run_extraction_details(
    result: dict[str, object],
) -> list[tuple[str, int, int | None, int | None, str | None]]:
    extraction_stats = result.get("extraction_stats")
    details: list[tuple[str, int, int | None, int | None, str | None]] = []
    if isinstance(extraction_stats, Mapping):
        for name, stats in extraction_stats.items():
            if not isinstance(stats, Mapping) or not any(
                field in stats
                for field in ("rows_extracted", "rows_skipped", "pages_visited")
            ):
                continue
            extracted = _recipe_run_count(stats.get("rows_extracted", 0))
            skipped = (
                _recipe_run_count(stats["rows_skipped"])
                if "rows_skipped" in stats
                else None
            )
            try:
                pages_visited = int(str(stats.get("pages_visited")))
            except (TypeError, ValueError):
                pages_visited = None
            if pages_visited is not None and pages_visited < 0:
                pages_visited = None
            stop_reason = stats.get("stop_reason")
            if not isinstance(stop_reason, str) or not stop_reason.strip():
                stop_reason = "未提供"
            details.append((str(name), extracted, skipped, pages_visited, stop_reason))
        if details:
            return details

    extraction_counts = result.get("extraction_counts")
    if isinstance(extraction_counts, Mapping) and extraction_counts:
        for name, counts in extraction_counts.items():
            if isinstance(counts, Mapping):
                extracted = _recipe_run_count(
                    counts.get("extracted", counts.get("rows_extracted", 0))
                )
                skipped = _recipe_run_count(counts["skipped"]) if "skipped" in counts else None
            else:
                extracted = _recipe_run_count(counts)
                skipped = None
            details.append((str(name), extracted, skipped, None, None))
        return details

    extracted = result.get("extracted")
    if isinstance(extracted, Mapping):
        return [
            (str(name), _recipe_run_count(value), None, None, None)
            for name, value in extracted.items()
        ]
    if isinstance(extracted, (list, tuple)):
        return [("提取结果", len(extracted), None, None, None)]
    return []


def _recipe_run_count(value: object) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, (list, tuple, set)):
        return len(value)
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return 0


def _print_named_recipe_result(result: dict[str, object]) -> None:
    status = "已完成" if _recipe_run_complete(result) else "未完成（部分结果）"
    print(f"任务配方{status}：{result['recipe']}")
    for step in result.get("step_results", []):
        step_number = step["step"]
        action = str(step["action"])
        detail = _failure_step_description(
            action, f"{step_number}. {step['result']}"
        )
        print(
            f"第 {step_number} 步（{_failure_action_label(action)}）：{detail}"
        )
    if result.get("extracted"):
        print("提取结果：")
        print(json.dumps(result["extracted"], ensure_ascii=False, indent=2))


def _print_page_change_report_locations(directory: str | Path) -> None:
    report_dir = Path(directory).expanduser().resolve()
    print(f"页面变化报告目录：{report_dir}")
    print(f"Markdown 报告：{report_dir / 'report.md'}")
    print(f"JSON 报告：{report_dir / 'report.json'}")
    print(f"改动前截图：{report_dir / 'before.png'}")
    print(f"改动后截图：{report_dir / 'after.png'}")


def _print_run_history_detail(
    record: dict[str, object],
    run_id: str,
    *,
    record_path: str | Path | None = None,
) -> None:
    print(f"运行记录：{record.get('run_id') or run_id}")
    print(f"任务配方：{record.get('recipe', '')}")
    print(f"状态：{record.get('status', 'unknown')}")
    if record.get("started_at"):
        print(f"开始时间：{record['started_at']}")
    if record.get("finished_at"):
        print(f"结束时间：{record['finished_at']}")
    steps = record.get("steps")
    if isinstance(steps, list):
        print(f"步骤数：{len(steps)}")
        for step in steps:
            if not isinstance(step, dict):
                continue
            number = step.get("step", "?")
            action = step.get("action", "")
            status = step.get("status", "")
            detail = step.get("result") or step.get("error") or ""
            suffix = f"：{detail}" if detail else ""
            print(f"第 {number} 步（{_failure_action_label(str(action))}）：{status}{suffix}")
    _print_download_summary(record, record_path=record_path)
    artifacts = record.get("artifacts")
    if isinstance(artifacts, list) and artifacts:
        print("产物：")
        for artifact in artifacts:
            print(f"- {artifact}")
    report = record.get("report")
    if report:
        print(f"执行报告：{report}")


def _print_download_summary(
    source: Mapping[str, object], *, record_path: str | Path | None = None
) -> None:
    from .run_summary import build_run_summary

    summary = build_run_summary(source, record_path=record_path)
    status_labels = {
        "none": "无下载",
        "completed": "已完成",
        "partial": "部分完成",
        "failed": "失败",
    }
    print(f"下载状态：{status_labels.get(summary.download_status, summary.download_status)}")
    if summary.downloads:
        for download in summary.downloads:
            print(
                f"下载文件：{download.filename}（{download.bytes} 字节），"
                f"保存至 {download.path}"
            )
    else:
        print("下载文件：无")
    if summary.download_failure_count:
        print(f"下载失败数：{summary.download_failure_count}")


def _parse_recipe_params(values: list[str]) -> dict[str, str]:
    params: dict[str, str] = {}
    for value in values:
        name, separator, content = value.partition("=")
        if not separator or not name.strip():
            raise ValueError(f"参数格式须为 键=值：{value}")
        params[name.strip()] = content
    return params


def _current_rerun_command() -> str:
    return shlex.join(["browser-pilot", *sys.argv[1:]])


def _apply_recipe_edits(recipe: dict[str, object], edits: list[str]) -> None:
    steps = recipe.get("steps")
    if not isinstance(steps, list):
        raise ValueError("任务配方必须包含步骤列表")

    for edit in edits:
        target, separator, value = edit.partition("=")
        step_number, dot, field = target.partition(".")
        if not separator or not dot or not field:
            raise ValueError(f"修改格式须为 步骤.字段=值：{edit}")
        try:
            index = int(step_number) - 1
        except ValueError as exc:
            raise ValueError(f"步骤编号必须是正整数：{step_number}") from exc
        if index < 0 or index >= len(steps):
            raise ValueError(f"步骤编号超出范围：{step_number}")
        step = steps[index]
        if not isinstance(step, dict) or len(step) != 1:
            raise ValueError(f"第 {step_number} 步格式无效")
        action, config = next(iter(step.items()))
        if not isinstance(config, dict):
            raise ValueError(f"第 {step_number} 步配置格式无效")
        if field == "selector":
            if action not in {"fill", "select", "click", "wait-for", "assert", "extract", "extract-table"}:
                raise ValueError(f"第 {step_number} 步不支持修改选择器")
        elif field == "value":
            if action not in {"fill", "select"}:
                raise ValueError(f"第 {step_number} 步不支持修改输入值")
        else:
            raise ValueError("只支持修改 selector 或 value 字段")
        if field == "selector" and not value:
            raise ValueError(f"第 {step_number} 步的选择器不能为空")
        config[field] = value


def _run_saved_session(args: argparse.Namespace) -> int:
    from playwright.sync_api import sync_playwright

    from .saved_sessions import SessionStore

    command = args.session_command
    if command == "list":
        sessions = SessionStore(args.profile).list()
        if not sessions:
            print("当前浏览器配置中没有已保存的会话。")
            return 0
        for saved in sessions:
            print(f"{saved.name} | {saved.updated_at.isoformat()}")
        return 0

    if command == "delete":
        saved = SessionStore(args.profile).delete(args.name)
        print(f"已删除会话：{saved.name}")
        return 0

    if command in {"save", "export"}:
        from .session_state_export import save_storage_state, storage_state_domains

        if args.headless and not args.url:
            raise ValueError("无头模式保存会话时必须提供 --url")
        headed = not args.headless
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=not headed)
            try:
                context = browser.new_context()
                try:
                    page = context.new_page()
                    if args.url:
                        page.goto(args.url, wait_until="domcontentloaded")
                    if headed:
                        prompt = "请在 Chromium 中完成登录，完成后回到此终端按 Enter 保存会话。"
                    else:
                        prompt = "请确保网页已自动完成登录，然后回到此终端按 Enter 保存会话。"
                    print(prompt, flush=True)
                    try:
                        input()
                    except EOFError:
                        raise ValueError("未收到确认输入，已取消会话保存") from None
                    storage_state = context.storage_state()
                    if command == "export":
                        saved_path, domains = save_storage_state(storage_state, args.path)
                        print(f"已导出登录状态文件：{saved_path}")
                    else:
                        saved = SessionStore(args.profile).save(
                            args.name, storage_state
                        )
                        saved_path = saved.path.resolve()
                        domains = storage_state_domains(storage_state)
                        print(f"已保存会话：{saved.name} | {saved.updated_at.isoformat()}")
                        print(f"会话文件：{saved_path}")
                    print(f"网站域名：{'、'.join(domains) if domains else '无'}")
                finally:
                    context.close()
            finally:
                browser.close()
        return 0

    if command == "load":
        if args.headless and not args.url:
            raise ValueError("无头模式加载会话时必须提供 --url")
        storage_state = SessionStore(args.profile).resolve(args.name)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=args.headless)
            try:
                context = browser.new_context(storage_state=str(storage_state))
                try:
                    page = context.new_page()
                    if args.url:
                        page.goto(args.url, wait_until="domcontentloaded")
                    if args.headless:
                        print("已在无头浏览器中加载会话并打开网页。", flush=True)
                    else:
                        print(
                            "已在 Chromium 中加载会话；检查完成后回到此终端按 Enter 结束。",
                            flush=True,
                        )
                        try:
                            input()
                        except EOFError:
                            pass
                finally:
                    context.close()
            finally:
                browser.close()
        return 0

    raise ValueError(f"未知会话命令：{command}")


def _run_session_bookmark(args: argparse.Namespace) -> int:
    from playwright.sync_api import sync_playwright

    from .browser_session import open_browser_session, save_browser_session
    from .session_bookmarks import (
        bookmark_page,
        delete_bookmark,
        get_bookmark,
        list_bookmarks,
    )

    command = args.bookmark_command
    profile = args.profile
    if command == "list":
        bookmarks = list_bookmarks(profile=profile)
        if not bookmarks:
            print("当前浏览器配置中没有网页收藏。")
            return 0
        for bookmark in bookmarks:
            note = f" | 备注：{bookmark.note}" if bookmark.note else ""
            print(
                f"书签编号：{bookmark.id} | {bookmark.title or '（无标题）'}"
                f" | {bookmark.url}{note}"
            )
        return 0

    if command == "delete":
        bookmark = delete_bookmark(args.id, profile=profile)
        print(f"已删除网页收藏：{bookmark.id} | {bookmark.title or bookmark.url}")
        return 0

    if command == "save" and args.headless and not args.url:
        raise ValueError("隐藏浏览器收藏时必须提供 --url")

    bookmark = get_bookmark(args.id, profile=profile) if command == "open" else None
    headed = not args.headless
    with sync_playwright() as playwright:
        context = open_browser_session(playwright, profile=profile, headed=headed)
        try:
            page = context.pages[0] if context.pages else context.new_page()
            if command == "save":
                if args.url:
                    page.goto(args.url, wait_until="domcontentloaded")
                if headed:
                    print("请在 Chromium 中导航到要收藏的页面，然后回到此终端按 Enter 保存。", flush=True)
                    try:
                        input()
                    except EOFError:
                        raise ValueError("未收到确认输入，已取消页面收藏") from None
                saved = bookmark_page(page, args.note, profile=profile)
                save_browser_session(context, profile=profile)
                print(f"书签编号：{saved.id}")
                print(f"页面标题：{saved.title or '（无标题）'}")
                print(f"页面网址：{saved.url}")
                if saved.note:
                    print(f"备注：{saved.note}")
            else:
                assert bookmark is not None
                page.goto(bookmark.url, wait_until="domcontentloaded")
                print(f"页面标题：{page.title() or bookmark.title or '（无标题）'}")
                print(f"页面网址：{page.url}")
                if headed:
                    print("页面已在 Chromium 中打开；操作完成后回到此终端按 Enter 结束。", flush=True)
                    try:
                        input()
                    except EOFError:
                        pass
                save_browser_session(context, profile=profile)
        finally:
            context.close()
    return 0


def _run_page_watch(args: argparse.Namespace) -> int:
    from .page_watch.capture import capture_page_content
    from .page_watch.report import compare_text, write_watch_report
    from .page_watch.store import WatchStore, normalize_text

    command_aliases = {
        "添加": "add",
        "列表": "list",
        "检查": "check",
        "确认": "accept",
        "删除": "remove",
    }
    command = command_aliases.get(args.watch_command, args.watch_command)
    store = WatchStore()
    if command == "list":
        watches = store.list()
        if not watches:
            print("当前没有已保存的网页监控任务。")
            return 0
        for watch in watches:
            print(
                f"{watch.name}  {watch.url}  选择器：{watch.selector}  "
                f"基准时间：{watch.baseline_captured_at}  "
                f"内容：{_preview(watch.baseline_text, 80)}"
            )
        return 0

    if command == "remove":
        removed = store.remove(args.name)
        print(f"已删除网页监控任务：{removed.name}")
        return 0

    if command == "add":
        pending = store.capture_path(args.name, "initial-pending") if args.screenshot else None
        result = capture_page_content(
            args.url,
            args.selector,
            screenshot_path=pending,
            headed=args.headed,
            profile_dir=args.profile,
        )
        if result.status != "ok":
            status = "找不到目标内容" if result.status == "missing" else "网页加载失败"
            print(f"检查状态：{status}", file=sys.stderr)
            if result.error:
                print(result.error, file=sys.stderr)
            return 1 if result.status == "missing" else 2
        assert result.text is not None
        try:
            watch = store.add(
                args.name,
                args.url,
                args.selector,
                normalize_text(result.text),
                result.captured_at,
                result.screenshot,
            )
        finally:
            if pending is not None:
                pending.unlink(missing_ok=True)
        print(f"已保存网页监控任务：{watch.name}")
        print(f"网页地址：{watch.url}")
        print(f"内容选择器：{watch.selector}")
        print(
            f"初始基准（{watch.baseline_captured_at}）："
            f"{_preview(watch.baseline_text)}"
        )
        return 0

    watch = store.get(args.name)
    if command == "accept":
        take_screenshot = args.screenshot or watch.baseline_screenshot is not None
        pending = store.capture_path(watch.name, "accept-pending") if take_screenshot else None
        result = capture_page_content(
            watch.url,
            watch.selector,
            screenshot_path=pending,
            headed=args.headed,
            profile_dir=args.profile,
        )
        if result.status != "ok":
            status = "找不到目标内容" if result.status == "missing" else "网页加载失败"
            print(f"检查状态：{status}，原有基准保持不变。", file=sys.stderr)
            if result.error:
                print(result.error, file=sys.stderr)
            return 1 if result.status == "missing" else 2
        assert result.text is not None
        try:
            accepted = store.accept(
                watch,
                normalize_text(result.text),
                result.captured_at,
                result.screenshot,
            )
        finally:
            if pending is not None:
                pending.unlink(missing_ok=True)
        print(f"已更新网页监控基准：{accepted.name}（{accepted.baseline_captured_at}）")
        print(f"基准内容：{_preview(accepted.baseline_text)}")
        return 0

    if command == "check":
        screenshot = store.capture_path(watch.name, "check") if args.screenshot else None
        result = capture_page_content(
            watch.url,
            watch.selector,
            screenshot_path=screenshot,
            headed=args.headed,
            profile_dir=args.profile,
        )
        current_text = normalize_text(result.text) if result.status == "ok" and result.text is not None else None
        if result.status == "missing":
            status = "找不到目标内容"
        elif result.status == "load-failed":
            status = "网页加载失败"
        else:
            status = "内容已变化" if current_text != watch.baseline_text else "内容未变化"

        report_path = args.report.expanduser().resolve() if args.report else store.report_path(
            watch.name, result.captured_at
        )
        report_path = write_watch_report(
            report_path,
            name=watch.name,
            url=watch.url,
            selector=watch.selector,
            status=status,
            baseline_text=watch.baseline_text,
            current_text=current_text,
            baseline_captured_at=watch.baseline_captured_at,
            current_captured_at=result.captured_at,
            error=result.error,
            before_screenshot=watch.baseline_screenshot,
            after_screenshot=result.screenshot if result.status == "ok" else None,
        )
        print(f"检查状态：{status}")
        print(f"监控任务：{watch.name}")
        print(f"网页地址：{watch.url}")
        print(f"内容选择器：{watch.selector}")
        print(f"上次结果（{watch.baseline_captured_at}）：{_preview(watch.baseline_text)}")
        if current_text is None:
            message = result.error or "未能读取目标内容。"
            print(f"本次结果（{result.captured_at}）：不可用 — {message}")
        else:
            print(f"本次结果（{result.captured_at}）：{_preview(current_text)}")
        if current_text is None:
            print("文字差异：无法比较")
        else:
            changes = compare_text(watch.baseline_text, current_text)
            print("文字差异：")
            for label, marker, entries in (
                ("新增", "+", changes["added"]),
                ("删除", "-", changes["deleted"]),
            ):
                print(f"{label}内容（{len(entries)} 段）：")
                if entries:
                    for entry in entries:
                        print(f"  {marker} {entry}")
                else:
                    print("  无")
            changed = changes["changed"]
            print(f"变化内容（{len(changed)} 处）：")
            if changed:
                for before, after in changed:
                    print(f"  - {before}")
                    print(f"  + {after}")
            else:
                print("  无")
        print(f"HTML 差异报告：{report_path}")
        markdown_report = report_path.with_suffix(".md")
        if markdown_report.is_file():
            print(f"Markdown 差异报告：{markdown_report}")
        if status == "找不到目标内容":
            return 1
        if status == "网页加载失败":
            return 2
        return 0

    raise ValueError(f"未知的网页监控子命令：{args.watch_command}")


def _preview(text: str, limit: int = 500) -> str:
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def _parse_region(value: str) -> tuple[int, int, int, int]:
    try:
        coordinates = tuple(int(part.strip()) for part in value.split(","))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("区域格式须为 x,y,width,height 四个整数") from exc
    if len(coordinates) != 4 or coordinates[2] <= 0 or coordinates[3] <= 0:
        raise argparse.ArgumentTypeError("区域格式须为 x,y,width,height，宽和高须为正数")
    if coordinates[0] < 0 or coordinates[1] < 0:
        raise argparse.ArgumentTypeError("区域的 x 和 y 坐标须大于或等于 0")
    return coordinates  # type: ignore[return-value]


def _parse_viewport(value: str) -> tuple[int, int]:
    from .screenshot_gallery.command import parse_viewport

    try:
        return parse_viewport(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _positive_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("请输入正整数") from exc
    if parsed < 1:
        raise argparse.ArgumentTypeError("数值须为正整数")
    return parsed


def _positive_float(value: str) -> float:
    try:
        parsed = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("请输入正数") from exc
    if parsed <= 0:
        raise argparse.ArgumentTypeError("数值须为正数")
    return parsed


def _png_dimensions(path: Path) -> tuple[int, int]:
    with path.open("rb") as image:
        header = image.read(24)
    if len(header) < 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
        raise ValueError(f"Baseline must be a PNG screenshot: {path}")
    return int.from_bytes(header[16:20], "big"), int.from_bytes(header[20:24], "big")


def _crop_baseline(
    baseline_path: Path,
    viewport: tuple[int, int],
    selected_region: tuple[int, int, int, int] | None,
    captured_size: tuple[int, int],
) -> None:
    """Crop a full-viewport baseline to match a cropped selector/region capture."""
    baseline_size = _png_dimensions(baseline_path)
    if selected_region is None or baseline_size == captured_size:
        if baseline_size != captured_size:
            raise ValueError(
                f"Baseline is {baseline_size[0]}x{baseline_size[1]}, but capture is "
                f"{captured_size[0]}x{captured_size[1]}"
            )
        return
    if baseline_size != viewport:
        raise ValueError(
            f"Selected capture is {captured_size[0]}x{captured_size[1]}; baseline must be "
            f"the full {viewport[0]}x{viewport[1]} viewport or an already-cropped matching image"
        )
    from PIL import Image

    x, y, width, height = selected_region
    with Image.open(baseline_path) as baseline:
        cropped = baseline.crop((x, y, x + width, y + height))
        cropped.save(baseline_path)


def _run_page_comparison(args: argparse.Namespace) -> int:
    from .page_compare.capture import VIEWPORTS, capture_page, compare_images
    from .page_compare.report import write_report

    output = args.out.expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)
    viewports: list[tuple[str, tuple[int, int], Path | None]] = []
    if args.compare_url:
        viewports = [(name, size, None) for name, size in VIEWPORTS.items()]
    elif args.baseline.is_dir():
        for name in VIEWPORTS:
            candidate = args.baseline / f"{name}.png"
            if candidate.is_file():
                viewports.append((name, _png_dimensions(candidate), candidate))
        if not viewports:
            raise ValueError("Baseline directory must contain desktop.png and/or mobile.png")
    else:
        baseline = args.baseline.expanduser().resolve()
        if not baseline.is_file():
            raise FileNotFoundError(f"Baseline image not found: {baseline}")
        dimensions = _png_dimensions(baseline)
        name = next((key for key, value in VIEWPORTS.items() if value == dimensions), "baseline")
        viewports = [(name, dimensions, baseline)]

    comparisons: list[dict[str, object]] = []
    for name, size, baseline in viewports:
        before_path = output / name / "before.png"
        after_path = output / name / "after.png"
        diff_path = output / name / "diff.png"
        for path in (before_path, after_path, diff_path):
            path.parent.mkdir(parents=True, exist_ok=True)

        before_capture = None
        if baseline is None:
            before_capture = capture_page(
                args.url, before_path, size, selector=args.selector, region=args.region,
                disable_animations=not args.enable_animations,
            )
            before_label = "first URL"
        else:
            if baseline.resolve() != before_path.resolve():
                shutil.copy2(baseline, before_path)
            before_label = "saved baseline"
        after_capture = capture_page(
            args.compare_url or args.url, after_path, size, selector=args.selector,
            region=args.region, disable_animations=not args.enable_animations,
        )
        if baseline is not None and (args.selector or args.region):
            target_region = after_capture.get("region") or args.region
            captured_size = (int(after_capture["width"]), int(after_capture["height"]))
            _crop_baseline(before_path, size, target_region, captured_size)
        image_result = compare_images(before_path, after_path, diff_path)
        width, height = image_result.get("dimensions", (image_result["width"], image_result["height"]))
        before_region = (
            before_capture.get("region") if before_capture is not None else (after_capture.get("region") or args.region)
        )
        after_region = after_capture.get("region") or args.region
        if args.selector:
            selection = {"kind": f"CSS selector {args.selector!r}", "before": before_region, "after": after_region}
        else:
            selection = after_region
        comparisons.append({
            "label": name,
            "before": before_path,
            "after": after_path,
            "diff": diff_path,
            "changed_pixels": image_result["changed_pixels"],
            "total_pixels": image_result["total_pixels"],
            "dimensions": (width, height),
            "selection": selection,
        })
        print(
            f"{name}: {image_result['changed_pixels']:,} changed pixels of "
            f"{image_result['total_pixels']:,}; compared {before_label} with "
            f"{args.compare_url or args.url}"
        )

    report = write_report(comparisons, output / "report.html")
    print(f"Visual difference report: {report}")
    if args.launch:
        try:
            opened = webbrowser.open(report.as_uri())
        except webbrowser.Error:
            opened = False
        if opened:
            print("Opened report in your browser.")
        else:
            print(f"No desktop browser is available; open {report} to view the report.")
    return 0


def _load_form_mapping(path: Path | None) -> dict[str, str] | None:
    if path is None:
        return None
    try:
        mapping = json.loads(path.expanduser().read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"字段映射不是有效的 JSON：{exc}") from exc
    if not isinstance(mapping, dict) or any(
        not isinstance(source, str)
        or not isinstance(target, str)
        or not source.strip()
        or not target.strip()
        for source, target in mapping.items()
    ):
        raise ValueError("字段映射必须是非空字符串组成的 JSON 对象")
    return mapping


def _local_recipe_url(recipe_path: Path) -> str | None:
    """Resolve a recipe-relative fixture path for the extract smoke workflow."""
    recipe = load_recipe(recipe_path)
    for step in recipe["steps"]:
        if "navigate" not in step:
            continue
        target = str(step["navigate"].get("url", ""))
        if not target or "://" in target or target.startswith("{{"):
            return None
        candidate = (recipe_path.expanduser().resolve().parent / target).resolve()
        if candidate.is_file():
            return candidate.as_uri()
        return None
    return None


if __name__ == "__main__":
    raise SystemExit(main())
