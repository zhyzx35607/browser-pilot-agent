"""Load and execute small Playwright browser recipes."""

from __future__ import annotations

import csv
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml
from playwright.sync_api import Page, sync_playwright


class RecipeError(ValueError):
    """Raised when a recipe is malformed or contains an unsupported step."""


def load_recipe(path: str | Path) -> dict[str, Any]:
    """Read and validate the basic structure of a YAML recipe."""
    recipe_path = Path(path)
    try:
        data = yaml.safe_load(recipe_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise RecipeError(f"Invalid YAML in {recipe_path}: {exc}") from exc

    if not isinstance(data, dict):
        raise RecipeError("A recipe must be a YAML mapping")
    steps = data.get("steps")
    if not isinstance(steps, list) or not steps:
        raise RecipeError("A recipe must contain a non-empty 'steps' list")
    for index, step in enumerate(steps, start=1):
        if not isinstance(step, dict) or len(step) != 1:
            raise RecipeError(f"Step {index} must contain exactly one action mapping")
        action = next(iter(step))
        if action not in {
            "navigate",
            "fill",
            "select",
            "click",
            "wait-for",
            "assert",
            "extract",
            "screenshot",
        }:
            raise RecipeError(f"Step {index} has unsupported action {action!r}")
        if not isinstance(step[action], dict):
            raise RecipeError(f"Step {index} action {action!r} must contain a mapping")
    return data


def run_recipe(
    recipe_path: str | Path,
    url: str | None = None,
    out: str | Path = "results",
    headed: bool = False,
) -> dict[str, Any]:
    """Run a recipe and save extraction files, screenshots, and a Markdown report."""
    recipe = load_recipe(recipe_path)
    output_dir = Path(out)
    output_dir.mkdir(parents=True, exist_ok=True)
    recipe_name = str(recipe.get("name") or Path(recipe_path).stem)
    started = datetime.now(timezone.utc)
    current_url = ""
    extracted: dict[str, list[dict[str, Any]]] = {}
    artifacts: list[str] = []
    step_reports: list[str] = []
    first_navigation = True

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=not headed)
        page = browser.new_page()
        try:
            for index, step in enumerate(recipe["steps"], start=1):
                action, config = next(iter(step.items()))
                if action == "navigate":
                    original_target = str(config.get("url", ""))
                    target = original_target
                    if not target:
                        raise RecipeError(f"Step {index} navigate requires 'url'")
                    target = _substitute_url(target, url)
                    if url and first_navigation and "{{url}}" not in original_target:
                        target = url
                    page.goto(target, wait_until=str(config.get("wait_until", "load")))
                    first_navigation = False
                    current_url = page.url
                    step_reports.append(f"{index}. Navigated to {current_url}")
                elif action == "fill":
                    selector = _required(config, "selector", index, action)
                    if "value" not in config or config["value"] is None:
                        raise RecipeError(f"Step {index} fill requires 'value'")
                    value = config["value"]
                    page.locator(str(selector)).fill(str(value))
                    step_reports.append(f"{index}. Filled {selector}")
                elif action == "select":
                    selector = _required(config, "selector", index, action)
                    if "value" not in config or config["value"] is None:
                        raise RecipeError(f"Step {index} select requires 'value'")
                    value = config["value"]
                    option = (
                        [str(item) for item in value]
                        if isinstance(value, list)
                        else str(value)
                    )
                    page.locator(str(selector)).select_option(option)
                    step_reports.append(f"{index}. Selected {value} in {selector}")
                elif action == "click":
                    selector = _required(config, "selector", index, action)
                    page.locator(str(selector)).click()
                    step_reports.append(f"{index}. Clicked {selector}")
                elif action == "wait-for":
                    selector = _required(config, "selector", index, action)
                    state = str(config.get("state", "visible"))
                    timeout = int(config.get("timeout", 30_000))
                    page.locator(str(selector)).wait_for(state=state, timeout=timeout)
                    step_reports.append(f"{index}. Waited for {selector} ({state})")
                elif action == "assert":
                    description = _assert(page, config, index)
                    step_reports.append(f"{index}. Asserted {description}")
                elif action == "extract":
                    rows = _extract(page, config, index)
                    name = str(config.get("name") or f"extract-{index}")
                    extracted[name] = rows
                    formats = _formats(config.get("format", recipe.get("format", "json")))
                    for output_format in formats:
                        path = output_dir / f"{_safe_name(name)}.{output_format}"
                        _write_rows(path, rows, output_format)
                        artifacts.append(path.name)
                    step_reports.append(f"{index}. Extracted {len(rows)} rows as {', '.join(formats)}")
                elif action == "screenshot":
                    screenshot_name = str(config.get("name") or f"step-{index}.png")
                    if not screenshot_name.lower().endswith(".png"):
                        screenshot_name += ".png"
                    path = output_dir / _safe_name(screenshot_name)
                    page.screenshot(path=str(path), full_page=bool(config.get("full_page", True)))
                    artifacts.append(path.name)
                    step_reports.append(f"{index}. Saved screenshot {path.name}")
            current_url = page.url
        finally:
            browser.close()

    finished = datetime.now(timezone.utc)
    report_path = output_dir / "report.md"
    _write_report(report_path, recipe_name, current_url, started, finished, step_reports, artifacts)
    return {
        "recipe": recipe_name,
        "url": current_url,
        "extracted": extracted,
        "artifacts": [str(output_dir / artifact) for artifact in artifacts],
        "report": str(report_path),
    }


def _extract(page: Page, config: dict[str, Any], index: int) -> list[dict[str, Any]]:
    selector = _required(config, "selector", index, "extract")
    elements = page.locator(str(selector)).all()
    fields = config.get("fields")
    if fields is None:
        fields = {"text": "text", "href": {"attribute": "href"}}
    if not isinstance(fields, dict):
        raise RecipeError(f"Step {index} extract 'fields' must be a mapping")

    rows: list[dict[str, Any]] = []
    for element in elements:
        row: dict[str, Any] = {}
        for field_name, field_source in fields.items():
            if isinstance(field_source, dict):
                if "attribute" in field_source:
                    value = element.get_attribute(str(field_source["attribute"]))
                elif "text" in field_source:
                    value = element.inner_text()
                else:
                    raise RecipeError(
                        f"Step {index} field {field_name!r} must define 'attribute' or 'text'"
                    )
            elif field_source == "text":
                value = element.inner_text()
            else:
                attribute = str(field_source)
                if attribute.startswith("@"):
                    attribute = attribute[1:]
                value = element.get_attribute(attribute)
            row[str(field_name)] = value.strip() if isinstance(value, str) else value
        rows.append(row)
    return rows


def _assert(page: Page, config: dict[str, Any], index: int) -> str:
    selector = _required(config, "selector", index, "assert")
    locator = page.locator(str(selector))
    checked = 0
    descriptions: list[str] = []

    if "text" in config:
        expected = str(config["text"])
        actual = locator.inner_text()
        contains = bool(config.get("contains", False))
        matches = expected in actual if contains else actual == expected
        if not matches:
            comparison = "contain" if contains else "equal"
            raise RecipeError(
                f"Step {index} assert expected text of {selector!r} to {comparison} {expected!r}, got {actual!r}"
            )
        descriptions.append(f"text of {selector} is {expected!r}")
        checked += 1

    if "value" in config:
        expected = str(config["value"])
        actual = locator.input_value()
        if actual != expected:
            raise RecipeError(
                f"Step {index} assert expected value of {selector!r} to equal {expected!r}, got {actual!r}"
            )
        descriptions.append(f"value of {selector} is {expected!r}")
        checked += 1

    if "visible" in config:
        expected_visible = bool(config["visible"])
        actual_visible = locator.is_visible()
        if actual_visible != expected_visible:
            raise RecipeError(
                f"Step {index} assert expected {selector!r} visible={expected_visible}, got {actual_visible}"
            )
        descriptions.append(f"{selector} visible={expected_visible}")
        checked += 1

    if not checked:
        raise RecipeError(
            f"Step {index} assert requires at least one of 'text', 'value', or 'visible'"
        )
    return ", ".join(descriptions)


def _required(config: dict[str, Any], key: str, index: int, action: str) -> Any:
    value = config.get(key)
    if value is None or value == "":
        raise RecipeError(f"Step {index} {action} requires {key!r}")
    return value


def _formats(value: Any) -> list[str]:
    formats = [value] if isinstance(value, str) else value
    if not isinstance(formats, list) or not formats:
        raise RecipeError("Extraction format must be 'json', 'csv', 'both', or a list")
    if formats == ["both"]:
        return ["json", "csv"]
    normalized = [str(item).lower() for item in formats]
    if any(item not in {"json", "csv"} for item in normalized):
        raise RecipeError("Extraction format must contain only 'json' and/or 'csv'")
    return normalized


def _write_rows(path: Path, rows: list[dict[str, Any]], output_format: str) -> None:
    if output_format == "json":
        path.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return
    fieldnames = list(rows[0]) if rows else []
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        if fieldnames:
            writer.writeheader()
            writer.writerows(rows)


def _write_report(
    path: Path,
    recipe_name: str,
    page_url: str,
    started: datetime,
    finished: datetime,
    step_reports: list[str],
    artifacts: list[str],
) -> None:
    lines = [
        f"# Browser Pilot run: {recipe_name}",
        "",
        f"- Page: {page_url or '(not navigated)'}",
        f"- Started: {started.isoformat(timespec='seconds')}",
        f"- Finished: {finished.isoformat(timespec='seconds')}",
        "",
        "## Steps",
        "",
        *(f"- {step}" for step in step_reports),
        "",
        "## Files",
        "",
        *(f"- [{artifact}]({artifact})" for artifact in artifacts),
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


def _safe_name(value: str) -> str:
    name = Path(value).name
    return re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip(".-") or "artifact"


def _substitute_url(target: str, url: str | None) -> str:
    if url is None:
        return target
    return target.replace("{{url}}", url)
