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
    type: (element.getAttribute('type') || '').toLowerCase(),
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
