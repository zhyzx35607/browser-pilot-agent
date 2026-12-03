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
