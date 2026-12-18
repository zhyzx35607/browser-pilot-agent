"""Command-line interface for saved form templates."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def add_parser(commands: argparse._SubParsersAction) -> None:
    manager = commands.add_parser(
        "form-template", help="保存、管理、预览和批量填入网页表单模板",
        description="在当前浏览器配置中保存填表模板。填入字段后不会自动提交表单。",
    )
    actions = manager.add_subparsers(dest="action", required=True)
    create = actions.add_parser("create", help="扫描网页字段并保存新模板")
    listing = actions.add_parser("list", help="列出已保存的模板")
    show = actions.add_parser("show", help="查看模板的网页地址、字段、启用状态和值")
    edit = actions.add_parser("edit", help="修改字段值并保存模板")
    copy = actions.add_parser("copy", help="将模板复制为独立副本")
    delete = actions.add_parser("delete", help="删除指定模板")
    preview = actions.add_parser("preview", help="对照网页预览待填内容，不写入字段")
    fill = actions.add_parser("fill", help="填入已启用且匹配的字段，支持 CSV 批量执行，不提交表单")
    studio = actions.add_parser("open", help="打开网页和填表模板编辑器")

    for parser in (create, show, edit, copy, delete, preview, fill):
        parser.add_argument("name", metavar="名称", help="模板名称")
    copy.add_argument("new_name", metavar="新名称", help="副本的模板名称")
    for parser in (create, studio):
        parser.add_argument("url", metavar="网页地址", help="包含表单的网页地址")
    studio.add_argument("--name", metavar="名称", help="打开时选中的模板名称")
    studio.add_argument(
        "--headed", action=argparse.BooleanOptionalAction, default=True,
        help="显示 Chromium 窗口（默认显示，使用 --no-headed 隐藏）",
    )
    for parser in (preview, fill):
        parser.add_argument("--url", metavar="网页地址", help="临时覆盖模板的网页地址")
    preview.add_argument(
        "--out", type=Path, metavar="目录",
        help="可选结果目录；指定后保存 JSON 预览报告",
    )
    fill.add_argument(
        "--csv", type=Path, metavar="文件", help="按 CSV 各行覆盖模板字段值"
    )
    fill.add_argument(
        "--out", type=Path, default=Path("results/form-templates"), metavar="目录",
        help="结果输出目录（默认：results/form-templates）",
    )
    for parser, operation in (
        (create, "仅选择显式指定的字段并设置值，省略 --set 时保存全部可扫描字段"),
        (edit, "覆盖字段值并启用该字段，保存到模板"),
        (preview, "为本次预览覆盖字段值并启用该字段"),
        (fill, "为本次填入覆盖字段值并启用该字段"),
    ):
        parser.add_argument(
            "--set", action="append", default=[], required=parser is edit, metavar="键=值",
            help=f"{operation}。键可用标签、name 属性或 CSS 选择器，可重复指定",
        )
    for parser in (create, preview, fill):
        parser.add_argument("--headed", action="store_true", help="显示 Chromium 窗口")
    for parser in (create, listing, show, edit, copy, delete, preview, fill, studio):
        parser.add_argument(
            "--profile", type=Path, metavar="配置目录",
            help="模板和浏览器会话所在目录，也可设置 BROWSER_PILOT_PROFILE",
        )


def run(args: argparse.Namespace) -> int:
    from .store import FormTemplateStore

    store = FormTemplateStore(args.profile)
    if args.action == "list":
        names = store.list()
        print("\n".join(names) if names else "当前浏览器配置中没有已保存的填表模板。")
    elif args.action == "show":
        template = store.get(args.name)
        print(f"填表模板：{template['name']}\n网页地址：{template['url']}")
        for field in template["fields"]:
            label = field.get("label") or field.get("name") or field.get("selector")
            value = json.dumps(field["value"], ensure_ascii=False)
            selection = "跳过" if field.get("skip") else "启用"
            print(
                f"  {label}（{field.get('type', '未知')}，"
                f"{field.get('selector', '')}，{selection}）：{value}"
            )
    elif args.action == "edit":
        from .command import with_values

        template = store.get(args.name)
        saved = store.edit(args.name, with_values(template["fields"], args.set))
        print(f"已保存修改：{saved['name']}")
    elif args.action == "copy":
        saved = store.copy(args.name, args.new_name)
        print(f"已复制填表模板：{args.name} → {saved['name']}")
    elif args.action == "delete":
        store.delete(args.name)
        print(f"已删除填表模板：{args.name}")
    elif args.action == "create":
        from .command import create_template

        saved = create_template(args, store)
        print(f"已创建填表模板：{saved['name']}（{len(saved['fields'])} 个字段）")
    else:
        from .command import run_page_command

        return run_page_command(args, store)
    return 0
