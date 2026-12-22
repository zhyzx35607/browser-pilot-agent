"""Export saved recipes as readable, standalone Playwright scripts."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

_ACTIONS = {
    "navigate",
    "fill",
    "select",
    "click",
    "wait-for",
    "screenshot",
    "assert",
    "extract",
}
_LABELS = {
    "navigate": "打开页面",
    "fill": "填写内容",
    "select": "选择选项",
    "click": "点击元素",
    "wait-for": "等待元素",
    "screenshot": "截取页面",
    "assert": "验证页面",
    "extract": "提取内容",
}
_PARAMETER = re.compile(r"\{\{param:([^\W\d][\w.-]*)\}\}")


def render_playwright_script(
    recipe: dict[str, Any] | list[dict[str, Any]],
) -> str:
    """Render a recipe mapping or its steps as a standalone Playwright script."""
    steps = _recipe_steps(recipe)
    recipe_format = recipe.get("format", "json") if isinstance(recipe, dict) else "json"
    parameter_names = sorted(_parameter_names(steps))
    has_parameters = bool(parameter_names)
    lines = [
        '"""由 Browser Pilot 配方导出的 Playwright 脚本。"""',
        "",
        "import csv",
        "import json",
        "import re",
        "from pathlib import Path",
    ]
    if has_parameters:
        lines.append("import argparse")
    lines.extend(
        [
            "",
            "from playwright.sync_api import sync_playwright",
            "",
            'OUTPUT_DIR = Path("results")',
            "OUTPUT_DIR.mkdir(parents=True, exist_ok=True)",
        ]
    )
    if has_parameters:
        lines.extend(
            [
                f"REQUIRED_PARAMS = {_literal(parameter_names)}",
                'PARAMETER_PATTERN = re.compile(r"\\{\\{param:([^\\W\\d][\\w.-]*)\\}\\}")',
                "",
                "",
                "def resolve_params(value, params):",
                "    if isinstance(value, str):",
                "        return PARAMETER_PATTERN.sub(lambda match: params[match.group(1)], value)",
                "    if isinstance(value, list):",
                "        return [resolve_params(item, params) for item in value]",
                "    if isinstance(value, dict):",
                "        return {key: resolve_params(item, params) for key, item in value.items()}",
                "    return value",
                "",
                "",
                "def parse_params() -> dict[str, str]:",
                '    parser = argparse.ArgumentParser(description="复跑导出的浏览器任务。必填参数：" + "、".join(REQUIRED_PARAMS) + "；所有参数都须通过 --param 键=值 提供，重复键以后者为准。")',
                '    parser.add_argument("--param", action="append", default=[], metavar="键=值", help="设置运行时参数，可重复指定")',
                "    arguments = parser.parse_args()",
                "    params = {}",
                "    for item in arguments.param:",
                '        if "=" not in item:',
                '            parser.error(f"--param 格式错误：{item!r}，应为 名称=值")',
                '        name, value = item.split("=", 1)',
                "        name = name.strip()",
                '        if not name:',
                '            parser.error("--param 参数名称不能为空")',
                "        params[name] = value",
                "    missing = [name for name in REQUIRED_PARAMS if name not in params]",
                "    if missing:",
                '        parser.exit(2, f"缺少配方参数：{\'、\'.join(missing)}。请使用 --param 名称=值 传入。\\n")',
                "    return params",
            ]
        )
    lines.extend(
        [
            "",
            "",
            "def safe_name(value: str) -> str:",
            "    name = Path(value).name",
            '    return re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip(".-") or "artifact"',
            "",
            "",
            "def main() -> int:" if has_parameters else "def main() -> None:",
        ]
    )
    if has_parameters:
        lines.append("    params = parse_params()")
    lines.extend(
        [
            "    with sync_playwright() as playwright:",
            "        browser = playwright.chromium.launch(headless=True)",
            "        context = browser.new_context()",
            "        page = context.new_page()",
            "        try:",
        ]
    )

    for index, step in enumerate(steps, start=1):
        action, config = next(iter(step.items()))
        description = config.get("description")
        if description is None:
            lines.append(f"            # 第 {index} 步：{_LABELS[action]}")
        elif not isinstance(description, str):
            raise ValueError(f"第 {index} 步的 description 必须是字符串")
        else:
            for description_line in description.splitlines() or [""]:
                lines.append(f"            # {description_line}")
        lines.extend(
            _render_step(
                action,
                config,
                index,
                recipe_format,
                parameterized=has_parameters,
            )
        )
        lines.append(f'            print("步骤 {index} 完成：{_LABELS[action]}")')
        lines.append("")

    if lines[-1] == "":
        lines.pop()
    lines.extend(
        [
            "        finally:",
            "            context.close()",
            "            browser.close()",
        ]
    )
    if has_parameters:
        lines.append("    return 0")
    lines.extend(
        [
            "",
            "",
            'if __name__ == "__main__":',
            "    raise SystemExit(main())" if has_parameters else "    main()",
            "",
        ]
    )
    return "\n".join(lines)


def save_playwright_script(
    recipe: dict[str, Any] | list[dict[str, Any]], path: str | Path
) -> Path:
    """Write a rendered recipe script and return the destination path."""
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(render_playwright_script(recipe), encoding="utf-8")
    return destination


def _recipe_steps(recipe: dict[str, Any] | list[dict[str, Any]]) -> list[dict[str, Any]]:
    if isinstance(recipe, list):
        steps = recipe
    elif isinstance(recipe, dict):
        steps = recipe.get("steps")
    else:
        raise ValueError("任务配方必须是映射或步骤列表")
    if not isinstance(steps, list) or not steps:
        raise ValueError("任务配方必须包含非空步骤列表")
    for index, step in enumerate(steps, start=1):
        if not isinstance(step, dict) or len(step) != 1:
            raise ValueError(f"第 {index} 步必须只包含一个操作")
        action, config = next(iter(step.items()))
        if action not in _ACTIONS:
            raise ValueError(f"第 {index} 步暂不支持导出操作 {action!r}")
        if not isinstance(config, dict):
            raise ValueError(f"第 {index} 步的操作配置必须是映射")
    return steps


def _render_step(
    action: str,
    config: dict[str, Any],
    index: int,
    recipe_format: Any,
    *,
    parameterized: bool = False,
) -> list[str]:
    if action == "navigate":
        target = str(_required(config, "url", index, action))
        wait_until = str(config.get("wait_until", "load"))
        return [
            f"            page.goto({_literal(target, parameterized=parameterized)}, wait_until={_literal(wait_until, parameterized=parameterized)})"
        ]

    if action == "screenshot":
        name = Path(str(config.get("name") or f"step-{index}.png")).name
        if not name.lower().endswith(".png"):
            name += ".png"
        return [
            f"            screenshot_path = OUTPUT_DIR / safe_name({_literal(name, parameterized=parameterized)})",
            "            page.screenshot(",
            "                path=str(screenshot_path),",
            f"                full_page={_literal(bool(config.get('full_page', True)))},",
            "            )",
            '            print(f"截图已保存：{screenshot_path}")',
        ]

    if action == "extract":
        return _render_extract(
            config,
            index,
            config.get("format", recipe_format),
            parameterized=parameterized,
        )

    selector = str(_required(config, "selector", index, action))
    locator = f"page.locator({_literal(selector, parameterized=parameterized)})"
    if action == "click":
        return [f"            {locator}.click()"]
    if action == "fill":
        value = str(_required(config, "value", index, action, allow_empty=True))
        return [f"            {locator}.fill({_literal(value, parameterized=parameterized)})"]
    if action == "select":
        value = _required(config, "value", index, action, allow_empty=True)
        if isinstance(value, list):
            value = [str(item) for item in value]
        else:
            value = str(value)
        return [
            f"            {locator}.select_option({_literal(value, parameterized=parameterized)})"
        ]
    if action == "wait-for":
        state = str(config.get("state", "visible"))
        timeout = config.get("timeout", 30_000)
        if _contains_parameter(timeout):
            rendered_timeout = f"int({_literal(timeout, parameterized=True)})"
        else:
            rendered_timeout = _literal(int(timeout))
        return [
            f"            {locator}.wait_for(state={_literal(state, parameterized=parameterized)}, timeout={rendered_timeout})"
        ]
    if action == "assert":
        return _render_assert(locator, config, index, parameterized=parameterized)
    raise ValueError(f"第 {index} 步暂不支持导出操作 {action!r}")


def _render_assert(
    locator: str,
    config: dict[str, Any],
    index: int,
    *,
    parameterized: bool = False,
) -> list[str]:
    lines: list[str] = []
    checks = 0
    if "text" in config:
        expected = _literal(str(config["text"]), parameterized=parameterized)
        actual = f"{locator}.inner_text()"
        if config.get("contains", False):
            lines.append(f"            assert {expected} in {actual}")
        else:
            lines.append(f"            assert {actual} == {expected}")
        checks += 1
    if "value" in config:
        lines.append(
            f"            assert {locator}.input_value() == {_literal(str(config['value']), parameterized=parameterized)}"
        )
        checks += 1
    if "visible" in config:
        visible = bool(config["visible"])
        lines.append(f"            assert {locator}.is_visible() is {visible}")
        checks += 1
    if checks == 0:
        raise ValueError(f"第 {index} 步 assert 至少需要 text、value 或 visible")
    return lines


def _render_extract(
    config: dict[str, Any],
    index: int,
    output_format: Any,
    *,
    parameterized: bool = False,
) -> list[str]:
    selector = str(_required(config, "selector", index, "extract"))
    fields = config.get("fields", {"text": "text", "href": {"attribute": "href"}})
    if not isinstance(fields, dict):
        raise ValueError(f"第 {index} 步 extract 的 fields 必须是映射")
    formats = [output_format] if isinstance(output_format, str) else output_format
    if not isinstance(formats, list) or not formats:
        raise ValueError("提取格式必须是 json、csv、both 或格式列表")
    if formats == ["both"]:
        formats = ["json", "csv"]
    formats = [str(item).lower() for item in formats]
    if any(item not in {"json", "csv"} for item in formats):
        raise ValueError("提取格式只能包含 json 和/或 csv")
    variable = f"elements_{index}"
    rows = f"rows_{index}"
    lines = [
        f"            {variable} = page.locator({_literal(selector, parameterized=parameterized)}).all()",
        f"            {rows} = []",
        f"            for element in {variable}:",
        "                row = {}",
    ]
    for field_name, source in fields.items():
        if source == "text":
            expression = "element.inner_text()"
        elif isinstance(source, dict) and "attribute" in source:
            expression = f"element.get_attribute({_literal(source['attribute'], parameterized=parameterized)})"
        elif isinstance(source, dict) and "text" in source:
            expression = "element.inner_text()"
        elif isinstance(source, str):
            expression = f"element.locator({_literal(source, parameterized=parameterized)}).first.inner_text()"
        else:
            raise ValueError(f"第 {index} 步 extract 字段 {field_name!r} 配置无效")
        lines.extend(
            [
                f"                value = {expression}",
                f"                row[{_literal(str(field_name), parameterized=parameterized)}] = value.strip() if isinstance(value, str) else value",
            ]
        )
    lines.extend([f"                {rows}.append(row)"])
    name = str(config.get("name") or f"extract-{index}")
    for output_kind in formats:
        output_path = f"{name}.{output_kind}"
        lines.append(
            f"            extraction_path = OUTPUT_DIR / safe_name({_literal(output_path, parameterized=parameterized)})"
        )
        if output_kind == "json":
            lines.append(
                f"            extraction_path.write_text(json.dumps({rows}, ensure_ascii=False, indent=2) + '\\n', encoding=\"utf-8\")"
            )
        else:
            lines.extend(
                [
                    f"            fieldnames = list({rows}[0]) if {rows} else []",
                    '            with extraction_path.open("w", encoding="utf-8", newline="") as output_file:',
                    "                writer = csv.DictWriter(output_file, fieldnames=fieldnames)",
                    "                if fieldnames:",
                    "                    writer.writeheader()",
                    f"                    writer.writerows({rows})",
                ]
            )
        lines.append('            print(f"提取结果已保存：{extraction_path}")')
    return lines


def _required(
    config: dict[str, Any],
    key: str,
    index: int,
    action: str,
    *,
    allow_empty: bool = False,
) -> Any:
    value = config.get(key)
    if value is None or (value == "" and not allow_empty):
        raise ValueError(f"第 {index} 步 {action} 缺少 {key!r}")
    return value


def _literal(value: Any, *, parameterized: bool = False) -> str:
    if value is None or isinstance(value, (str, int, float, bool, list, dict)):
        literal = repr(value)
        if parameterized and _contains_parameter(value):
            return f"resolve_params({literal}, params)"
        return literal
    raise ValueError(f"无法将 {type(value).__name__} 导出为 Python 常量")


def _parameter_names(value: Any) -> set[str]:
    if isinstance(value, dict):
        return set().union(*(_parameter_names(item) for item in value.values()))
    if isinstance(value, list):
        return set().union(*(_parameter_names(item) for item in value))
    if isinstance(value, str):
        return {match.group(1) for match in _PARAMETER.finditer(value)}
    return set()


def _contains_parameter(value: Any) -> bool:
    if isinstance(value, str):
        return _PARAMETER.search(value) is not None
    if isinstance(value, (list, dict)):
        items = value.values() if isinstance(value, dict) else value
        return any(_contains_parameter(item) for item in items)
    return False
