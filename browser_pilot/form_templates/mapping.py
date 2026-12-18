"""Collect, preview, and safely fill reusable mappings for web forms."""

from __future__ import annotations

import json
import re
from typing import Any

from playwright.sync_api import Frame, Page

from ..form_map.scanner import scan_fields


_SUPPORTED_TYPES = {
    "text",
    "email",
    "number",
    "search",
    "tel",
    "url",
    "date",
    "datetime-local",
    "month",
    "time",
    "week",
    "textarea",
    "select-one",
    "select-multiple",
    "checkbox",
    "radio",
}
_SENSITIVE_AUTOCOMPLETE = {
    "cc-csc",
    "cc-exp",
    "cc-exp-month",
    "cc-exp-year",
    "cc-number",
    "current-password",
    "new-password",
    "one-time-code",
    "transaction-authorization",
}
_SENSITIVE_NAME = re.compile(r"(?:password|passwd|secret|token|cvv|cvc|ssn|otp)", re.I)
_POSITIONAL_SELECTOR = re.compile(
    r":(?:nth-(?:child|last-child|of-type|last-of-type)|first-child|last-child|only-child)"
    r"|(?:^|\s|>>)nth=|xpath=.*\[\s*\d+\s*\]",
    re.I,
)

_READ_FIELD_SCRIPT = r"""id => {
  const element = window.__browserPilotFormMapFields?.nodes.get(id);
  if (!element?.isConnected) return null;
  const tag = element.tagName.toLowerCase();
  const type = tag === 'input' ? element.type.toLowerCase() :
    tag === 'select' ? (element.multiple ? 'select-multiple' : 'select-one') :
    tag === 'textarea' ? 'textarea' : 'unsupported';
  const selected = tag === 'select'
    ? Array.from(element.selectedOptions, option => option.value) : [];
  const options = tag === 'select'
    ? Array.from(element.options, option => ({label: option.label, value: option.value})) : [];
  const value = type === 'checkbox' || type === 'radio' ? element.checked :
    type === 'select-multiple' ? selected :
    type === 'select-one' ? (selected[0] || '') :
    (element.value || '');
  const idSelector = element.id ? `#${CSS.escape(element.id)}` : '';
  const nameSelector = element.name
    ? `${tag}[name=${CSS.escape(element.name)}]` : '';
  const choiceSelector = (type === 'radio' || type === 'checkbox') && element.name
    ? `${tag}[name=${CSS.escape(element.name)}][value=${CSS.escape(element.value)}]` : '';
  return {
    type,
    tag,
    name: element.getAttribute('name') || '',
    idSelector,
    nameSelector,
    choiceSelector,
    value,
    options,
    disabled: element.matches(':disabled') || element.getAttribute('aria-disabled') === 'true',
    autocomplete: (element.getAttribute('autocomplete') || '').toLowerCase().trim(),
    sensitiveName: `${element.getAttribute('name') || ''} ${element.id || ''}`
  };
}"""


def collect_fields(page: Page) -> list[dict[str, Any]]:
    """Collect visible, supported controls without reading sensitive values."""
    fields: list[dict[str, Any]] = []
    scanned = scan_fields(page)
    frames = page.frames
    for scanned_field in scanned:
        frame_index = scanned_field["frame_index"]
        if frame_index >= len(frames):
            continue
        frame = frames[frame_index]
        snapshot = frame.evaluate(_READ_FIELD_SCRIPT, scanned_field["id"])
        if not snapshot or not _is_collectable(snapshot):
            continue

        selector = _stable_selector(frame, snapshot, scanned_field["label"])
        field: dict[str, Any] = {
            "label": scanned_field["label"],
            "selector": selector or "",
            "type": snapshot["type"],
            "name": snapshot["name"],
            "value": snapshot["value"],
            "required": scanned_field["required"],
            "disabled": snapshot["disabled"],
            "frame_kind": "main" if frame == page.main_frame else "iframe",
        }
        if snapshot["type"].startswith("select-"):
            field["options"] = snapshot["options"]
        if snapshot["type"] == "radio" or (
            snapshot["type"] == "checkbox" and snapshot["name"]
        ):
            field["group_name"] = snapshot["name"]
        if frame != page.main_frame:
            field["frame_url"] = frame.url
            field["frame_name"] = frame.name
        fields.append(field)
    return fields


def preview_fields(page: Page, fields: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Report whether each saved field can be uniquely matched on the page."""
    plans = _plan_fields(page, fields)
    return [plan["result"] for plan in plans]


def fill_fields(page: Page, fields: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Fill uniquely matched fields only; this function never submits a form."""
    plans = _plan_fields(page, fields)
    selected_radios: dict[tuple[int, str], int] = {}
    for plan in plans:
        result = plan["result"]
        field = plan["field"]
        if result["status"] != "matched" or field.get("skip"):
            continue
        if field.get("type") == "radio" and field.get("value") is True:
            key = (plan["frame_index"], str(field.get("group_name") or field.get("name") or ""))
            selected_radios[key] = selected_radios.get(key, 0) + 1

    for plan in plans:
        result = plan["result"]
        field = plan["field"]
        if field.get("skip"):
            result.update(status="skipped", message="该字段已标记为跳过。")
            continue
        if result["status"] != "matched":
            result.update(status="skipped", message=f"未填写：{result['message']}")
            continue
        if "value" not in field:
            result.update(status="failed", message="模板缺少字段值，无法填写。")
            continue

        kind = str(field.get("type") or "")
        if kind == "radio" and field.get("value") is True:
            key = (plan["frame_index"], str(field.get("group_name") or field.get("name") or ""))
            if selected_radios.get(key, 0) > 1:
                result.update(status="failed", message="同一单选组有多个选项被选中，已跳过。")
                continue
        try:
            _fill_locator(plan["locator"], field)
        except Exception:  # Playwright errors are reported per field; other fields may proceed.
            result.update(status="failed", message="填写失败，请检查控件类型和字段值。")
        else:
            result.update(status="filled", message="已填写，未提交表单。")
    return [plan["result"] for plan in plans]


def _plan_fields(page: Page, fields: list[dict[str, Any]]) -> list[dict[str, Any]]:
    scanned = scan_fields(page)
    plans: list[dict[str, Any]] = []
    for field in fields:
        template = dict(field) if isinstance(field, dict) else {}
        result = {**template, "status": "missing", "message": "当前页面未找到匹配字段。"}
        plan: dict[str, Any] = {
            "field": template,
            "result": result,
            "locator": None,
            "frame_index": -1,
        }
        if template.get("skip"):
            result.update(status="skipped", message="该字段已标记为跳过。")
            plans.append(plan)
            continue

        frame, frame_index, frame_status = _resolve_frame(page, template)
        if frame is None:
            result.update(status=frame_status, message="无法安全确定字段所在的页面框架。")
            plans.append(plan)
            continue
        plan["frame_index"] = frame_index
        locator, match_status = _resolve_locator(frame, template)
        if locator is None:
            status, message = {
                "ambiguous": ("ambiguous", "存在多个可能控件，未自动选择。"),
                "missing": ("missing", "当前页面未找到唯一匹配控件。"),
            }.get(match_status, ("missing", "当前页面未找到唯一匹配控件。"))
            result.update(status=status, message=message)
            plans.append(plan)
            continue

        try:
            if not locator.is_visible() or not _is_scanned_target(
                frame, locator, scanned, frame_index
            ):
                result.update(status="missing", message="匹配控件当前不可见或已离开字段地图。")
                plans.append(plan)
                continue
            current = locator.evaluate(
                "element => ({tag: element.tagName.toLowerCase(), "
                "type: element.tagName === 'INPUT' ? element.type.toLowerCase() : "
                "element.tagName === 'SELECT' ? (element.multiple ? 'select-multiple' : 'select-one') : "
                "element.tagName === 'TEXTAREA' ? 'textarea' : 'unsupported', "
                "disabled: element.matches(':disabled') || element.getAttribute('aria-disabled') === 'true'})"
            )
        except Exception:
            result.update(status="missing", message="匹配控件已失效，请刷新页面后重试。")
            plans.append(plan)
            continue

        if current["type"] not in _SUPPORTED_TYPES or current["type"] != template.get("type"):
            result.update(status="ambiguous", message="控件类型与模板不符，未自动填写。")
        elif current["disabled"]:
            result.update(status="disabled", message="匹配控件已禁用，无法填写。")
        else:
            result.update(status="matched", message="已找到唯一匹配控件。")
            plan["locator"] = locator
        plans.append(plan)
    return plans


def _resolve_frame(
    page: Page, field: dict[str, Any]
) -> tuple[Frame | None, int, str]:
    if field.get("frame_kind", "main") == "main":
        return page.main_frame, page.frames.index(page.main_frame), "matched"
    url = field.get("frame_url")
    name = field.get("frame_name")
    if not isinstance(url, str):
        return None, -1, "missing"
    candidates = [frame for frame in page.frames if frame != page.main_frame and frame.url == url]
    if isinstance(name, str):
        candidates = [frame for frame in candidates if frame.name == name]
    if len(candidates) == 1:
        frame = candidates[0]
        return frame, page.frames.index(frame), "matched"
    return None, -1, "ambiguous" if candidates else "missing"


def _resolve_locator(frame: Frame, field: dict[str, Any]) -> tuple[Any | None, str]:
    selectors: list[tuple[str, Any]] = []
    selector = field.get("selector")
    if isinstance(selector, str) and selector.strip() and not _POSITIONAL_SELECTOR.search(selector):
        if selector.startswith("label="):
            try:
                label = json.loads(selector[len("label="):])
            except (json.JSONDecodeError, TypeError):
                label = selector[len("label="):]
            if isinstance(label, str):
                selectors.append(("selector", frame.get_by_label(label, exact=True)))
        else:
            try:
                selectors.append(("selector", frame.locator(selector)))
            except Exception:
                pass
    label = field.get("label")
    if isinstance(label, str) and label.strip():
        selectors.append(("label", frame.get_by_label(label, exact=True)))

    saw_ambiguous = False
    for _, locator in selectors:
        try:
            count = locator.count()
        except Exception:
            continue
        if count == 1:
            return locator, "matched"
        if count > 1:
            saw_ambiguous = True
    return None, "ambiguous" if saw_ambiguous else "missing"


def _stable_selector(frame: Frame, snapshot: dict[str, Any], label: str) -> str | None:
    candidates = [snapshot.get("idSelector"), snapshot.get("choiceSelector"), snapshot.get("nameSelector")]
    for candidate in candidates:
        if not isinstance(candidate, str) or not candidate:
            continue
        try:
            if frame.locator(candidate).count() == 1:
                return candidate
        except Exception:
            continue
    if label:
        try:
            if frame.get_by_label(label, exact=True).count() == 1:
                return "label=" + json.dumps(label, ensure_ascii=False)
        except Exception:
            pass
    return None


def _is_collectable(snapshot: dict[str, Any]) -> bool:
    if snapshot["type"] not in _SUPPORTED_TYPES:
        return False
    if snapshot["type"] == "password" or snapshot["type"] == "file":
        return False
    if snapshot["autocomplete"] in _SENSITIVE_AUTOCOMPLETE:
        return False
    return not _SENSITIVE_NAME.search(snapshot["sensitiveName"])


def _is_scanned_target(
    frame: Frame,
    locator: Any,
    scanned: list[dict[str, Any]],
    frame_index: int,
) -> bool:
    field_ids = [item["id"] for item in scanned if item["frame_index"] == frame_index]
    if not field_ids:
        return False
    return bool(
        locator.evaluate(
            "(element, ids) => ids.some(id => "
            "window.__browserPilotFormMapFields?.nodes.get(id) === element)",
            field_ids,
        )
    )


def _fill_locator(locator: Any, field: dict[str, Any]) -> None:
    kind = field.get("type")
    value = field["value"]
    if kind == "checkbox":
        if not isinstance(value, bool):
            raise ValueError("checkbox value must be a boolean")
        locator.check() if value else locator.uncheck()
    elif kind == "radio":
        if not isinstance(value, bool):
            raise ValueError("radio value must be a boolean")
        if value:
            locator.check()
    elif kind.startswith("select-"):
        options = field.get("options", [])
        requested = value if isinstance(value, list) else [value]
        if kind == "select-multiple" and not isinstance(value, list):
            raise ValueError("multiple select value must be a list")
        if kind == "select-one" and isinstance(value, list):
            raise ValueError("single select value must be a string")
        selected_values = [_resolve_option(requested_option, options) for requested_option in requested]
        locator.select_option(selected_values if kind == "select-multiple" else selected_values[0])
    elif isinstance(value, str):
        locator.fill(value)
    else:
        raise ValueError("text field value must be a string")


def _resolve_option(value: Any, options: list[dict[str, Any]]) -> str:
    if not isinstance(value, str):
        raise ValueError("select option must be a string")
    matches = [
        option
        for option in options
        if value in {str(option.get("value", "")), str(option.get("label", ""))}
    ]
    if len(matches) != 1:
        raise ValueError("select option is missing or ambiguous")
    return str(matches[0].get("value", ""))
