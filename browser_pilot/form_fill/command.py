"""Load a record and fill matching visible controls with Playwright."""

from __future__ import annotations

import csv
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

from ..browser_session import open_browser_session, save_browser_session


def load_record(path: str | Path) -> dict[str, Any]:
    """Read a single record from a JSON object or one-row CSV file."""
    record_path = Path(path)
    suffix = record_path.suffix.lower()
    if suffix == ".json":
        try:
            record = json.loads(record_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON in {record_path}: {exc}") from exc
        if not isinstance(record, dict):
            raise ValueError("JSON form data must be an object of field names and values")
        return record
    if suffix == ".csv":
        with record_path.open(encoding="utf-8-sig", newline="") as source:
            rows = list(csv.DictReader(source))
        if not rows or not rows[0]:
            raise ValueError("CSV form data must contain a header and one record")
        if len(rows) > 1:
            raise ValueError("CSV form data must contain exactly one record row")
        return rows[0]
    raise ValueError("Form data file must end in .json or .csv")


def preview_form_fill_csv(
    csv_path: str | Path, mapping: dict[str, str] | None = None
) -> dict[str, Any]:
    """Preview every CSV row and its corresponding form field values."""
    headers, rows = _load_csv_rows(csv_path)
    resolved_mapping = _resolve_csv_mapping(headers, mapping)
    preview_rows = [
        {
            "row": row_number,
            "values": values,
            "mapped_values": {
                resolved_mapping[column]: values[column] for column in headers
            },
        }
        for row_number, values in rows
    ]
    return {
        "headers": headers,
        "mapping": resolved_mapping,
        "rows": preview_rows,
        "row_count": len(preview_rows),
    }


def run_form_fill_csv(
    url: str,
    csv_path: str | Path,
    out: str | Path = "results",
    *,
    mapping: dict[str, str] | None = None,
    headed: bool = False,
    profile: str | Path | None = None,
    on_row: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Submit CSV rows one at a time in the shared persistent browser session."""
    headers, source_rows = _load_csv_rows(csv_path)
    resolved_mapping = _resolve_csv_mapping(headers, mapping)
    output_dir = Path(out).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    report_path = output_dir / "form-fill-report.json"
    result: dict[str, Any] = {
        "url": url,
        "csv": str(Path(csv_path).expanduser().resolve()),
        "mapping": resolved_mapping,
        "rows": [],
        "report": str(report_path),
    }

    _write_batch_report(report_path, result)
    with sync_playwright() as playwright:
        context = open_browser_session(playwright, headed=headed, profile=profile)
        try:
            page = context.new_page()
            for row_number, values in source_rows:
                row_result = {
                    "row": row_number,
                    "status": "failed",
                    "values": values,
                    "matched": {},
                    "feedback": "",
                }
                try:
                    row_result.update(
                        _submit_csv_row(page, url, headers, resolved_mapping, values)
                    )
                except Exception as exc:  # noqa: BLE001 - record this row and continue
                    row_result["error"] = str(exc)
                    row_result["feedback"] = _visible_feedback(page)
                result["rows"].append(row_result)
                _write_batch_report(report_path, result)
                if on_row is not None:
                    on_row(row_result.copy())
        finally:
            try:
                save_browser_session(context, profile=profile)
            finally:
                context.close()

    result["submitted_count"] = sum(
        row["status"] == "submitted" for row in result["rows"]
    )
    result["failed_count"] = sum(
        row["status"] == "failed" for row in result["rows"]
    )
    _write_batch_report(report_path, result)
    return result


def _load_csv_rows(csv_path: str | Path) -> tuple[list[str], list[tuple[int, dict[str, str]]]]:
    path = Path(csv_path).expanduser()
    if path.suffix.lower() != ".csv":
        raise ValueError("批量表单数据文件必须是 .csv")
    source = path.open(encoding="utf-8-sig", newline="")
    with source:
        reader = csv.reader(source)
        try:
            raw_headers = next(reader)
        except StopIteration as exc:
            raise ValueError("CSV 必须包含表头和至少一条数据") from exc
        headers = [header.strip() for header in raw_headers]
        if not headers or any(not header for header in headers):
            raise ValueError("CSV 表头不能为空")
        if len(set(headers)) != len(headers):
            raise ValueError("CSV 表头不能重复")

        rows: list[tuple[int, dict[str, str]]] = []
        for raw_values in reader:
            if not raw_values or all(not value.strip() for value in raw_values):
                continue
            row_number = len(rows) + 1
            if len(raw_values) != len(headers):
                raise ValueError(
                    f"CSV 第 {row_number} 行有 {len(raw_values)} 个值，"
                    f"表头有 {len(headers)} 列"
                )
            rows.append((row_number, dict(zip(headers, raw_values))))
    if not rows:
        raise ValueError("CSV 必须包含至少一条数据")
    return headers, rows


def _resolve_csv_mapping(
    headers: list[str], mapping: dict[str, str] | None
) -> dict[str, str]:
    requested = mapping or {}
    if not isinstance(requested, dict):
        raise TypeError("字段映射必须是 CSV 列名到网页字段的 JSON 对象")
    unknown_columns = set(requested) - set(headers)
    if unknown_columns:
        raise ValueError("字段映射引用了不存在的 CSV 列: " + ", ".join(sorted(unknown_columns)))
    resolved: dict[str, str] = {}
    destination_sources: dict[str, tuple[str, str]] = {}
    for header in headers:
        target = requested.get(header, header)
        if not isinstance(target, str) or not target.strip():
            raise ValueError(f"CSV 列 {header!r} 的网页字段映射不能为空")
        target = target.strip()
        normalized_target = _normalize(target)
        if normalized_target in destination_sources:
            previous_target, previous_header = destination_sources[normalized_target]
            raise ValueError(
                f"CSV 列 {previous_header!r} 和 {header!r} "
                f"映射到了同一个网页字段 {previous_target!r}"
            )
        destination_sources[normalized_target] = (target, header)
        resolved[header] = target
    return resolved


def _write_batch_report(path: Path, result: dict[str, Any]) -> None:
    path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def _submit_csv_row(
    page: Any,
    url: str,
    headers: list[str],
    mapping: dict[str, str],
    values: dict[str, str],
) -> dict[str, Any]:
    page.goto(url, wait_until="domcontentloaded")
    fields = _discover_fields(page)
    planned: list[tuple[str, dict[str, Any], str]] = []
    assigned: set[str] = set()
    matched: dict[str, str] = {}
    for header in headers:
        target = mapping[header]
        candidates = _find_target_fields(fields, target)
        if not candidates:
            raise ValueError(f"网页中找不到映射字段 {target!r}（CSV 列 {header!r}）")
        if len(candidates) > 1:
            raise ValueError(f"网页字段 {target!r} 对应多个控件")
        field = candidates[0]
        if field["key"] in assigned:
            raise ValueError(f"多个 CSV 列映射到了同一个网页字段 {field['key']!r}")
        assigned.add(field["key"])
        planned.append((header, field, values[header]))
        matched[header] = field["key"]

    form_indexes = {
        control_metadata["form_index"]
        for _, field, _ in planned
        for _, control_metadata in field["controls"][:1]
    }
    if len(form_indexes) != 1 or next(iter(form_indexes)) < 0:
        raise ValueError("映射字段必须属于同一个 HTML 表单")
    form = page.locator("form").nth(next(iter(form_indexes)))

    for _, field, value in planned:
        _fill_discovered_field(field, value)

    invalid_count = form.locator(":invalid").count()
    if invalid_count:
        raise ValueError(f"网页表单校验失败，有 {invalid_count} 个无效字段")

    previous_body_text = page.locator("body").inner_text()
    navigation_response = None
    try:
        with page.expect_navigation(
            wait_until="domcontentloaded", timeout=2_000
        ) as navigation:
            form.evaluate("form => form.requestSubmit()")
        navigation_response = navigation.value
    except PlaywrightTimeoutError:
        # JavaScript forms often accept the submit event without navigating.
        try:
            page.wait_for_function(
                "previous => (document.body?.innerText || '').trim() !== previous",
                arg=previous_body_text.strip(),
                timeout=2_000,
            )
        except PlaywrightTimeoutError:
            pass
    feedback = _visible_feedback(page)
    if navigation_response is not None and navigation_response.status >= 400:
        return {
            "matched": matched,
            "feedback": feedback,
            "status": "failed",
            "error": f"网页提交返回 HTTP {navigation_response.status}",
        }
    if _feedback_reports_failure(feedback):
        return {
            "matched": matched,
            "feedback": feedback,
            "status": "failed",
            "error": "网页反馈表明提交未成功",
        }
    if navigation_response is None:
        current_body_text = page.locator("body").inner_text().strip()
        if current_body_text == previous_body_text.strip():
            return {
                "matched": matched,
                "feedback": feedback,
                "status": "failed",
                "error": "网页未导航且没有可见变化，无法确认提交结果",
            }
    return {"matched": matched, "feedback": feedback, "status": "submitted"}


def _find_target_fields(fields: list[dict[str, Any]], target: str) -> list[dict[str, Any]]:
    normalized = _normalize(target)
    aliases = [
        field
        for field in fields
        if normalized
        in {
            _normalize(field["key"]),
            _normalize(field["name"]),
            _normalize(field["id"]),
            _normalize(field["label"]),
        }
    ]
    if aliases:
        return _unique_fields(aliases)

    matches: list[dict[str, Any]] = []
    for field in fields:
        for control, _ in field["controls"]:
            try:
                if control.evaluate("(element, selector) => element.matches(selector)", target):
                    matches.append(field)
                    break
            except PlaywrightError:
                return []
    return _unique_fields(matches)


def _visible_feedback(page: Any) -> str:
    messages: list[str] = []
    for selector in (
        "#submission-feedback",
        "[role='alert']",
        "[role='status']",
        "[aria-live]",
        ".alert",
        ".message",
    ):
        for node in page.locator(selector).all():
            if not node.is_visible():
                continue
            text = node.inner_text().strip()
            if text and text not in messages:
                messages.append(text)
    if messages:
        return "\n".join(messages)[:1200]
    try:
        return page.locator("body").inner_text().strip()[:1200]
    except PlaywrightError:
        return ""


def _feedback_reports_failure(feedback: str) -> bool:
    normalized = _normalize(feedback)
    failure_phrases = (
        "submission failed",
        "failed to submit",
        "could not submit",
        "unable to submit",
        "request failed",
        "validation failed",
        "invalid input",
        "error occurred",
        "error message",
        "error:",
        "error -",
        "提交失败",
        "提交未成功",
        "未能提交",
        "无法提交",
        "校验失败",
        "验证失败",
        "输入无效",
        "发生错误",
        "提交出错",
        "错误：",
        "错误:",
    )
    return any(phrase in normalized for phrase in failure_phrases)


def run_form_fill(
    data_path: str | Path,
    url: str,
    out: str | Path = "results",
    headed: bool = False,
    submit: bool = False,
    pause: bool = True,
    on_review: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Fill visible controls, save a pre-submit screenshot, and optionally submit."""
    record = load_record(data_path)
    output_dir = Path(out).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    screenshot_path = output_dir / "form-fill.png"
    matched: dict[str, str] = {}
    values: dict[str, Any] = {}
    unmatched: list[str] = []

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=not headed)
        page = browser.new_page()
        try:
            page.goto(url, wait_until="domcontentloaded")
            controls = page.locator("input, textarea, select, [contenteditable='true']")
            named_controls: dict[str, list[tuple[Any, dict[str, str]]]] = {}
            for control in controls.all():
                if not control.is_visible():
                    continue
                metadata = control.evaluate(_CONTROL_METADATA)
                if metadata["type"] in {
                    "hidden",
                    "submit",
                    "button",
                    "reset",
                    "image",
                    "file",
                }:
                    continue
                name = _normalize(metadata["name"])
                if name:
                    named_controls.setdefault(name, []).append((control, metadata))

            for key, value in record.items():
                requested_name = _normalize(str(key))
                candidates = named_controls.get(requested_name, [])
                if len(candidates) != 1:
                    unmatched.append(str(key))
                    continue
                control, metadata = candidates[0]
                _fill_control(control, metadata, value)
                matched[str(key)] = metadata["name"]
                values[str(key)] = value

            page.screenshot(path=str(screenshot_path), full_page=True)
            result = {
                "matched": matched,
                "values": values,
                "unmatched": unmatched,
                "screenshot": str(screenshot_path),
                "url": page.url,
                "submitted": False,
            }
            if on_review is not None:
                on_review(
                    {
                        **result,
                        "matched": matched.copy(),
                        "values": values.copy(),
                        "unmatched": unmatched.copy(),
                    }
                )

            submitted = False
            if submit:
                form = page.locator("form").first
                if form.count() == 0:
                    raise ValueError("The page has no form to submit")
                try:
                    with page.expect_navigation(
                        wait_until="domcontentloaded", timeout=5_000
                    ):
                        form.evaluate("form => form.requestSubmit()")
                except PlaywrightTimeoutError:
                    # Client-side forms can accept the submit event without navigating.
                    pass
                submitted = True
            elif pause:
                try:
                    input("Review the form, submit it yourself if desired, then press Enter to close Chromium. ")
                except EOFError:
                    pass

            result["url"] = page.url
            result["submitted"] = submitted
            return result
        finally:
            browser.close()


def inspect_form(
    url: str,
    values_path: str | Path = "form-values.json",
    *,
    headed: bool = False,
    profile: str | Path | None = None,
) -> dict[str, Any]:
    """Discover visible form fields and write an editable JSON values template."""
    template_path = Path(values_path).expanduser().resolve()
    template_path.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        context = open_browser_session(playwright, headed=headed, profile=profile)
        try:
            page = context.new_page()
            page.goto(url, wait_until="domcontentloaded")
            fields = _discover_fields(page)
            template = {field["key"]: _template_value(field) for field in fields}
            template_path.write_text(
                json.dumps(template, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            return {"url": page.url, "fields": _public_fields(fields), "values": template,
                    "template": str(template_path)}
        finally:
            try:
                save_browser_session(context, profile=profile)
            finally:
                context.close()


def run_reviewable_form_fill(
    url: str,
    values_path: str | Path,
    out: str | Path = "results",
    *,
    headed: bool = True,
    profile: str | Path | None = None,
    pause: bool = True,
    on_plan: Callable[[dict[str, Any]], None] | None = None,
    on_field_selection: Callable[[str, list[str]], str | None] | None = None,
) -> dict[str, Any]:
    """Fill a visible form and leave its persistent browser open for review."""
    record = load_record(values_path)
    output_dir = Path(out).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    screenshot_path = output_dir / "form-fill.png"

    with sync_playwright() as playwright:
        context = open_browser_session(playwright, headed=headed, profile=profile)
        try:
            page = context.new_page()
            page.goto(url, wait_until="domcontentloaded")
            fields = _discover_fields(page)
            by_key = {_normalize(field["key"]): field for field in fields}
            alias_map: dict[str, list[dict[str, Any]]] = {}
            for field in fields:
                for alias in (field["label"], field["name"], field["id"]):
                    if alias:
                        alias_map.setdefault(_normalize(alias), []).append(field)

            matched: dict[str, str] = {}
            values: dict[str, Any] = {}
            unmatched: list[str] = []
            ambiguous: dict[str, list[str]] = {}
            planned: list[tuple[str, dict[str, Any], Any]] = []
            pending: list[tuple[str, Any, list[dict[str, Any]]]] = []
            assigned: set[str] = set()
            for supplied_key, value in record.items():
                normalized_key = _normalize(str(supplied_key))
                exact = by_key.get(normalized_key)
                candidates = [exact] if exact else _unique_fields(alias_map.get(normalized_key, []))
                if len(candidates) == 0:
                    unmatched.append(str(supplied_key))
                    pending.append((str(supplied_key), value, fields.copy()))
                elif len(candidates) > 1:
                    ambiguous[str(supplied_key)] = [field["key"] for field in candidates]
                    pending.append((str(supplied_key), value, candidates))
                elif candidates[0]["key"] in assigned:
                    ambiguous[str(supplied_key)] = [candidates[0]["key"]]
                    pending.append((str(supplied_key), value, [field for field in fields if field["key"] not in assigned]))
                else:
                    field = candidates[0]
                    assigned.add(field["key"])
                    planned.append((str(supplied_key), field, value))
                    matched[str(supplied_key)] = field["key"]
                    values[str(supplied_key)] = value

            plan = {
                "url": page.url,
                "fields": _public_fields(fields),
                "matched": matched.copy(),
                "values": values.copy(),
                "unmatched": unmatched.copy(),
                "ambiguous": {key: candidates.copy() for key, candidates in ambiguous.items()},
            }
            if on_plan is not None:
                on_plan(plan)

            for supplied_key, value, candidates in pending:
                if on_field_selection is None or not candidates:
                    continue
                selected_key = on_field_selection(
                    supplied_key, [field["key"] for field in candidates]
                )
                selected = next(
                    (
                        field
                        for field in candidates
                        if _normalize(field["key"]) == _normalize(selected_key or "")
                    ),
                    None,
                )
                if selected is None or selected["key"] in assigned:
                    continue
                assigned.add(selected["key"])
                planned.append((supplied_key, selected, value))
                matched[supplied_key] = selected["key"]
                values[supplied_key] = value
                if supplied_key in unmatched:
                    unmatched.remove(supplied_key)
                ambiguous.pop(supplied_key, None)

            for _, field, value in planned:
                _fill_discovered_field(field, value)

            final_plan = {
                **plan,
                "matched": matched.copy(),
                "values": values.copy(),
                "unmatched": unmatched.copy(),
                "ambiguous": {key: candidates.copy() for key, candidates in ambiguous.items()},
            }
            filled = {
                field["key"]: _read_discovered_field(field)
                for _, field, _ in planned
            }
            page.screenshot(path=str(screenshot_path), full_page=True)
            result = {
                **final_plan,
                "filled": filled,
                "screenshot": str(screenshot_path),
                "submitted": False,
            }
            if pause:
                try:
                    input("Review the filled form, submit it yourself if desired, then press Enter to close Chromium. ")
                except EOFError:
                    pass
            result["url"] = page.url
            return result
        finally:
            try:
                save_browser_session(context, profile=profile)
            finally:
                context.close()


def _discover_fields(page: Any) -> list[dict[str, Any]]:
    controls = page.locator("input, textarea, select")
    fields: list[dict[str, Any]] = []
    radio_groups: dict[tuple[int, str], dict[str, Any]] = {}
    for index, control in enumerate(controls.all(), start=1):
        if not control.is_visible():
            continue
        metadata = control.evaluate(_DISCOVERY_METADATA)
        if metadata["type"] in {"hidden", "submit", "button", "reset", "image", "file"}:
            continue
        if metadata["tag"] == "input" and metadata["type"] not in {
            "text", "email", "number", "password", "search", "tel", "url",
            "date", "datetime-local", "month", "time", "week", "checkbox", "radio",
        }:
            continue
        if metadata["type"] == "radio":
            group_id = (
                (metadata["form_index"], metadata["name"])
                if metadata["name"]
                else (metadata["form_index"], metadata["id"] or f"radio-{index}")
            )
            field = radio_groups.get(group_id)
            if field is None:
                label = metadata["group_label"] or metadata["name"] or f"Unlabeled radio group {index}"
                field = {
                    "label": label,
                    "name": metadata["name"],
                    "id": metadata["id"],
                    "type": "radio",
                    "tag": "input",
                    "options": [],
                    "controls": [],
                }
                fields.append(field)
                radio_groups[group_id] = field
            field["options"].append({"label": metadata["label"], "value": metadata["value"]})
            field["controls"].append((control, metadata))
            continue

        label = metadata["label"] or metadata["name"] or metadata["id"] or f"Unlabeled field {index}"
        field = {
            "label": label,
            "name": metadata["name"],
            "id": metadata["id"],
            "type": (
                "select-multiple"
                if metadata["tag"] == "select" and metadata["multiple"]
                else (
                    metadata["type"]
                    or ("text" if metadata["tag"] == "input" else metadata["tag"])
                )
            ),
            "tag": metadata["tag"],
            "options": metadata["options"],
            "controls": [(control, metadata)],
        }
        fields.append(field)

    label_counts: dict[str, int] = {}
    for field in fields:
        key = _normalize(field["label"])
        label_counts[key] = label_counts.get(key, 0) + 1
    used: set[str] = set()
    for index, field in enumerate(fields, start=1):
        key = field["label"]
        if label_counts[_normalize(key)] > 1:
            qualifier = field["name"] or field["id"] or str(index)
            key = f"{key} [{qualifier}]"
        if _normalize(key) in used:
            key = f"{key} [#{index}]"
        field["key"] = key
        used.add(_normalize(key))
    return fields


def _public_fields(fields: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "key": field["key"],
            "label": field["label"],
            "type": field["type"],
            "name": field["name"],
            "options": field["options"],
        }
        for field in fields
    ]


def _template_value(field: dict[str, Any]) -> Any:
    if field["type"] == "checkbox":
        return False
    if field["type"] == "select-multiple":
        return []
    return ""


def _fill_discovered_field(field: dict[str, Any], value: Any) -> None:
    if field["type"] == "radio":
        wanted = _normalize(str(value))
        matches = [
            (control, metadata)
            for control, metadata in field["controls"]
            if wanted in {_normalize(metadata["value"]), _normalize(metadata["label"])}
        ]
        if len(matches) != 1:
            options = ", ".join(option["label"] or option["value"] for option in field["options"])
            raise ValueError(f"Value {value!r} does not select one option for {field['key']!r}; options: {options}")
        matches[0][0].check()
        return

    control, metadata = field["controls"][0]
    if field["type"] == "checkbox":
        if _as_bool(value):
            control.check()
        else:
            control.uncheck()
    elif field["tag"] == "select":
        requested = value if isinstance(value, list) else [value]
        option_values: list[str] = []
        for requested_option in requested:
            wanted = _normalize(str(requested_option))
            options = [
                option
                for option in metadata["options"]
                if wanted in {_normalize(option["value"]), _normalize(option["label"])}
            ]
            if len(options) != 1:
                raise ValueError(f"Value {requested_option!r} is not a unique option for {field['key']!r}")
            option_values.append(options[0]["value"])
        control.select_option(value=option_values if metadata["multiple"] else option_values[0])
    else:
        control.fill("" if value is None else str(value))


def _read_discovered_field(field: dict[str, Any]) -> Any:
    if field["type"] == "radio":
        for control, metadata in field["controls"]:
            if control.is_checked():
                return metadata["value"]
        return ""
    control, metadata = field["controls"][0]
    if field["type"] == "checkbox":
        return control.is_checked()
    if field["tag"] == "select":
        selected = control.evaluate(
            "element => Array.from(element.selectedOptions, option => option.value)"
        )
        return selected if metadata["multiple"] else (selected[0] if selected else "")
    return control.input_value()


def _unique_fields(fields: list[dict[str, Any]]) -> list[dict[str, Any]]:
    unique: dict[str, dict[str, Any]] = {field["key"]: field for field in fields}
    return list(unique.values())


_DISCOVERY_METADATA = """element => {
  const cleanText = node => {
    const copy = node.cloneNode(true);
    copy.querySelectorAll('input, select, textarea, button').forEach(control => control.remove());
    return (copy.innerText || copy.textContent || '').trim();
  };
  const labels = element.labels ? Array.from(element.labels) : [];
  const labelledBy = (element.getAttribute('aria-labelledby') || '')
    .split(/\\s+/).filter(Boolean)
    .map(id => document.getElementById(id)).filter(Boolean)
    .map(node => node.innerText || node.textContent || '').join(' ').trim();
  const label = element.getAttribute('aria-label') || labelledBy || labels.map(cleanText).join(' ').trim();
  const group = element.closest('fieldset');
  const legend = group && group.querySelector('legend');
  const groupLabel = legend ? cleanText(legend) : '';
  const options = element.tagName.toLowerCase() === 'select'
    ? Array.from(element.options).map(option => ({value: option.value, label: option.label}))
    : [];
  return {
    label: label.trim(), group_label: groupLabel,
    name: element.getAttribute('name') || '', id: element.id || '',
    type: element.type.toLowerCase(),
    value: element.value || '', tag: element.tagName.toLowerCase(),
    options, multiple: element.multiple === true,
    form_index: element.form ? Array.from(document.forms).indexOf(element.form) : -1
  };
}"""


def _fill_control(control: Any, metadata: dict[str, str], value: Any) -> None:
    value_text = "" if value is None else str(value)
    kind = metadata["type"]
    if kind == "checkbox":
        if _as_bool(value):
            control.check()
        else:
            control.uncheck()
    elif kind == "radio":
        if _as_bool(value):
            control.check()
    elif metadata["tag"] == "select":
        try:
            control.select_option(value=value_text)
        except PlaywrightError:
            control.select_option(label=value_text)
    elif metadata["tag"] in {"textarea", "input"} or metadata["contenteditable"] == "true":
        control.fill(value_text)


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    return str(value).strip().casefold() in {"true", "yes", "y", "1", "on"}


def _normalize(value: str) -> str:
    return " ".join(value.casefold().split())


_CONTROL_METADATA = """element => {
  const labels = element.labels ? Array.from(element.labels) : [];
  const labelText = labels.map(label => {
    const copy = label.cloneNode(true);
    copy.querySelectorAll('input, select, textarea, button, [contenteditable="true"]')
      .forEach(control => control.remove());
    return copy.innerText || copy.textContent || '';
  }).join(' ');
  const labelledBy = (element.getAttribute('aria-labelledby') || '')
    .split(/\\s+/)
    .filter(Boolean)
    .map(id => document.getElementById(id)?.innerText || document.getElementById(id)?.textContent || '')
    .join(' ');
  const name = element.getAttribute('aria-label') || labelledBy || labelText || element.title || '';
  return {
    name: name.trim(),
    tag: element.tagName.toLowerCase(),
    type: (element.getAttribute('type') || '').toLowerCase(),
    contenteditable: element.getAttribute('contenteditable') || ''
  };
}"""
