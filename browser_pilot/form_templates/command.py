"""Browser operations for saved form templates."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from playwright.sync_api import Page, sync_playwright

from ..browser_session import open_browser_session, save_browser_session
from .mapping import collect_fields, fill_fields, preview_fields
from .store import FormTemplateStore


def with_values(
    fields: list[dict[str, Any]], assignments: list[str] | None
) -> list[dict[str, Any]]:
    """Copy fields and enable those explicitly assigned with ``key=value``."""
    updated = [dict(field) for field in fields]
    assigned: set[int] = set()
    for assignment in assignments or []:
        key, separator, raw_value = assignment.partition("=")
        key = key.strip()
        if not separator or not key:
            raise ValueError(f"字段值必须采用 键=值 格式：{assignment!r}")
        matches = [
            index
            for index, field in enumerate(updated)
            if key in {field.get("label"), field.get("name"), field.get("selector")}
        ]
        if not matches:
            raise ValueError(f"模板中找不到字段：{key}")
        if len(matches) > 1:
            raise ValueError(f"字段名称不唯一，请改用 CSS 选择器：{key}")
        index = matches[0]
        if index in assigned:
            raise ValueError(f"同一命令不能重复设置字段：{key}")
        assigned.add(index)
        field = updated[index]
        kind = field.get("type")
        value: Any = raw_value
        if kind in {"checkbox", "radio"}:
            normalized = raw_value.strip().casefold()
            if normalized in {"true", "1", "yes", "on", "是"}:
                value = True
            elif normalized in {"false", "0", "no", "off", "否"}:
                value = False
            else:
                raise ValueError(f"复选框或单选框的值必须是 true 或 false：{key}")
        elif kind == "select-multiple":
            try:
                value = json.loads(raw_value)
            except json.JSONDecodeError as exc:
                raise ValueError(
                    f"多选字段的值必须是 JSON 文本数组：{key}"
                ) from exc
            if not isinstance(value, list) or not all(
                isinstance(item, str) for item in value
            ):
                raise ValueError(f"多选字段的值必须是 JSON 文本数组：{key}")
        field["value"] = value
        field["skip"] = False
    return updated


def create_template(args: Any, store: FormTemplateStore) -> dict[str, Any]:
    """Open a form, collect safe visible fields, and persist a template."""
    with sync_playwright() as playwright:
        context = open_browser_session(
            playwright, headed=args.headed, profile=args.profile
        )
        try:
            page = _page_for_url(context, args.url)
            _navigate(page, args.url)
            fields = collect_fields(page)
            if not fields:
                raise ValueError("网页上没有可保存的受支持表单字段")
            if args.set:
                for field in fields:
                    field["skip"] = True
            fields = with_values(fields, args.set)
            return store.create(args.name, page.url, fields)
        finally:
            try:
                save_browser_session(context, profile=args.profile)
            finally:
                context.close()


def run_page_command(args: Any, store: FormTemplateStore) -> int:
    """Preview or fill a saved template, or open the interactive studio."""
    template = store.get(args.name) if args.action != "open" else None
    url = args.url or template["url"] if template else args.url
    fields = (
        with_values(template["fields"], args.set)
        if template and args.action in {"preview", "fill"}
        else template["fields"] if template else []
    )

    with sync_playwright() as playwright:
        context = open_browser_session(
            playwright, headed=args.headed, profile=args.profile
        )
        try:
            page = _page_for_url(context, url)
            _navigate(page, url)
            if args.action == "open":
                from .studio import open_studio

                studio = open_studio(page, store, args.name)
                studio.wait_for_event("close", timeout=0)
                return 0

            if args.action == "preview":
                results = preview_fields(page, fields)
            elif args.action == "fill":
                if args.csv:
                    rows = _read_csv(args.csv)
                else:
                    rows = [(1, {})]
                report: dict[str, Any] = {
                    "template": template["name"],
                    "url": page.url,
                    "rows": [],
                }
                output_dir = args.out.expanduser().resolve()
                output_dir.mkdir(parents=True, exist_ok=True)
                for row_number, values in rows:
                    row_fields = with_values(fields, [
                        f"{key}={value}" for key, value in values.items()
                    ]) if values else fields
                    if row_number > 1 or len(rows) > 1:
                        _navigate(page, url)
                    row_results = fill_fields(page, row_fields)
                    label_values = _result_values(row_results)
                    screenshot = output_dir / f"row-{row_number:03d}.png"
                    row_path = output_dir / f"row-{row_number:03d}.json"
                    page.screenshot(path=str(screenshot), full_page=True)
                    row = {
                        "row": row_number,
                        "url": page.url,
                        "filled": label_values["filled"],
                        "skipped": label_values["skipped"],
                        "failed": label_values["failed"],
                        "fields": row_results,
                        "screenshot": str(screenshot),
                    }
                    row_path.write_text(
                        json.dumps(row, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8",
                    )
                    report["rows"].append(row)
                report_path = output_dir / "report.json"
                report_path.write_text(
                    json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
                print(f"填入结果：{report_path}")
                print(f"逐条截图和 JSON：{output_dir}")
                return 0
            else:
                raise ValueError(f"不支持的模板操作：{args.action}")

            _print_results(results, args.action)
            if args.out:
                output_dir = args.out.expanduser().resolve()
                output_dir.mkdir(parents=True, exist_ok=True)
                report_path = output_dir / "preview.json"
                report_path.write_text(
                    json.dumps(
                        {"template": template["name"], "url": page.url, "fields": results},
                        ensure_ascii=False,
                        indent=2,
                    ) + "\n",
                    encoding="utf-8",
                )
                print(f"预览报告：{report_path}")
            return 0
        finally:
            try:
                save_browser_session(context, profile=args.profile)
            finally:
                context.close()


def _page_for_url(context: Any, url: str) -> Page:
    pages = context.pages
    page = next((candidate for candidate in reversed(pages) if candidate.url == "about:blank"), None)
    return page or context.new_page()


def _navigate(page: Page, url: str) -> None:
    if not url:
        raise ValueError("请提供网页地址")
    response = page.goto(url, wait_until="domcontentloaded")
    if response is not None and response.status >= 400:
        raise ValueError(f"网页返回 HTTP {response.status}：{page.url}")


def _read_csv(path: str | Path) -> list[tuple[int, dict[str, str]]]:
    csv_path = Path(path).expanduser()
    if csv_path.suffix.lower() != ".csv":
        raise ValueError("批量模板数据文件必须是 .csv")
    try:
        with csv_path.open(encoding="utf-8-sig", newline="") as source:
            reader = csv.reader(source)
            try:
                headers = [value.strip() for value in next(reader)]
            except StopIteration as exc:
                raise ValueError("CSV 必须包含表头和至少一条数据") from exc
            if not headers or any(not header for header in headers):
                raise ValueError("CSV 表头不能为空")
            if len(set(headers)) != len(headers):
                raise ValueError("CSV 表头不能重复")
            rows: list[tuple[int, dict[str, str]]] = []
            for row_number, raw_values in enumerate(reader, start=1):
                if not raw_values or all(not value.strip() for value in raw_values):
                    continue
                if len(raw_values) != len(headers):
                    raise ValueError(
                        f"CSV 第 {row_number} 行有 {len(raw_values)} 个值，"
                        f"表头有 {len(headers)} 列"
                    )
                rows.append((len(rows) + 1, dict(zip(headers, raw_values))))
            if not rows:
                raise ValueError("CSV 必须包含至少一条数据")
            return rows
    except OSError as exc:
        raise ValueError(f"无法读取 CSV 文件：{csv_path}") from exc


def _result_values(results: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    grouped = {"filled": {}, "skipped": {}, "failed": {}}
    for field in results:
        key = field.get("label") or field.get("name") or field.get("selector") or "未命名字段"
        if key in grouped["filled"] or key in grouped["skipped"] or key in grouped["failed"]:
            key = f"{key} ({field.get('selector') or field.get('name')})"
        status = field.get("status")
        if status == "filled":
            grouped["filled"][key] = field.get("value")
        elif status == "failed":
            grouped["failed"][key] = field.get("message", "填写失败")
        else:
            grouped["skipped"][key] = field.get("message", "未填写")
    return grouped


def _print_results(results: list[dict[str, Any]], action: str) -> None:
    heading = "预览结果" if action == "preview" else "填入结果"
    print(heading)
    for result in results:
        label = result.get("label") or result.get("name") or result.get("selector") or "未命名字段"
        status = result.get("status") or "unknown"
        status_text = {
            "matched": "可匹配",
            "filled": "已填入",
            "skipped": "跳过",
            "missing": "跳过（未找到）",
            "ambiguous": "跳过（匹配不唯一）",
            "disabled": "跳过（字段已禁用）",
            "failed": "失败",
        }.get(status, status)
        value = json.dumps(result.get("value"), ensure_ascii=False)
        print(f"  {label}：{status_text}，待填值 {value}")
