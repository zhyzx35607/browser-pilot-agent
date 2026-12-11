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
            "extract-table",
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
    output_file: str | Path | None = None,
    session: str | None = None,
    storage_state_file: str | Path | None = None,
    profile: str | Path | None = None,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run a recipe and save extraction files, screenshots, and a Markdown report."""
    recipe = load_recipe(recipe_path)
    output_dir = Path(out)
    output_dir.mkdir(parents=True, exist_ok=True)
    recipe_name = str(recipe.get("name") or Path(recipe_path).stem)
    started = datetime.now(timezone.utc)
    current_url = ""
    extracted: dict[str, list[dict[str, Any]]] = {}
    extraction_stats: dict[str, dict[str, int]] = {}
    extraction_counts: dict[str, dict[str, int]] = {}
    artifacts: list[str] = []
    final_screenshot: Path | None = None
    screenshots_to_capture: list[Path] = []
    step_reports: list[str] = []
    first_navigation = True

    table_steps = [
        step["extract-table"] for step in recipe["steps"] if "extract-table" in step
    ]
    if output_file is not None and len(table_steps) != 1:
        raise RecipeError("--out file requires exactly one extract-table step")
    requested_output = (
        Path(output_file).expanduser().resolve() if output_file is not None else None
    )
    requested_format: str | None = None
    if requested_output is not None:
        requested_format = requested_output.suffix.lower().lstrip(".")
        if requested_format not in {"csv", "json"}:
            raise RecipeError("Extraction output file must end in .csv or .json")

    if session is not None and storage_state_file is not None:
        raise RecipeError("--session 与 --storage-state 不能同时使用")
    if session is not None:
        from .saved_sessions import resolve_session

        state_path = resolve_session(session, profile=profile)
    elif storage_state_file is not None:
        state_path = Path(storage_state_file).expanduser().resolve()
    else:
        state_path = None

    if state_path is not None:
        from .session_state_export import load_storage_state

        storage_state = load_storage_state(state_path)
    else:
        storage_state = None

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=not headed)
        try:
            context = (
                browser.new_context(storage_state=storage_state)
                if storage_state is not None
                else browser.new_context()
            )
            try:
                page = context.new_page()
                for index, step in enumerate(recipe["steps"], start=1):
                    action, raw_config = next(iter(step.items()))
                    config = _substitute_params(raw_config, params or {}, index)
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
                        formats = _formats(
                            config.get("format", recipe.get("format", "json"))
                        )
                        for output_format in formats:
                            path = output_dir / f"{_safe_name(name)}.{output_format}"
                            _write_rows(path, rows, output_format)
                            artifacts.append(path.name)
                        step_reports.append(
                            f"{index}. Extracted {len(rows)} rows as {', '.join(formats)}"
                        )
                    elif action == "extract-table":
                        name = str(config.get("name") or f"table-{index}")
                        rows, stats = _extract_table(page, config, index)
                        extracted[name] = rows
                        extraction_stats[name] = stats
                        extraction_counts[name] = {
                            "extracted": stats["rows_extracted"],
                            "skipped": stats["rows_skipped"],
                        }

                        formats = _formats(
                            config.get("format", recipe.get("format", "csv"))
                        )
                        if requested_format is not None:
                            formats = [requested_format]
                        for output_format in formats:
                            if requested_output is not None:
                                path = requested_output
                                path.parent.mkdir(parents=True, exist_ok=True)
                            else:
                                path = output_dir / f"{_safe_name(name)}.{output_format}"
                            _write_rows(
                                path,
                                rows,
                                output_format,
                                fieldnames=list(config["columns"]),
                            )
                            artifacts.append(
                                str(path) if requested_output is not None else path.name
                            )

                        if requested_output is not None:
                            screenshot_path = requested_output.with_suffix(".png")
                        else:
                            screenshot_path = output_dir / f"{_safe_name(name)}-final.png"
                        artifacts.append(
                            str(screenshot_path)
                            if requested_output is not None
                            else screenshot_path.name
                        )
                        screenshots_to_capture.append(screenshot_path)
                        final_screenshot = screenshot_path
                        step_reports.append(
                            f"{index}. Extracted {stats['rows_extracted']} rows from "
                            f"{stats['pages_visited']} page(s), skipped {stats['rows_skipped']} empty rows"
                        )
                    elif action == "screenshot":
                        screenshot_name = str(config.get("name") or f"step-{index}.png")
                        if not screenshot_name.lower().endswith(".png"):
                            screenshot_name += ".png"
                        path = output_dir / _safe_name(screenshot_name)
                        page.screenshot(
                            path=str(path), full_page=bool(config.get("full_page", True))
                        )
                        artifacts.append(path.name)
                        step_reports.append(f"{index}. Saved screenshot {path.name}")
                current_url = page.url
                for screenshot_path in screenshots_to_capture:
                    screenshot_path.parent.mkdir(parents=True, exist_ok=True)
                    page.screenshot(path=str(screenshot_path), full_page=True)
            finally:
                context.close()
        finally:
            browser.close()

    finished = datetime.now(timezone.utc)
    report_path = (
        requested_output.with_suffix(".report.md")
        if requested_output is not None
        else output_dir / "report.md"
    )
    _write_report(
        report_path,
        recipe_name,
        current_url,
        started,
        finished,
        step_reports,
        artifacts,
        extraction_stats,
        final_screenshot,
    )
    return {
        "recipe": recipe_name,
        "url": current_url,
        "extracted": extracted,
        "extraction_stats": extraction_stats,
        "extraction_counts": extraction_counts,
        "steps": step_reports,
        "step_results": [
            {
                "step": index,
                "action": next(iter(step)),
                "result": report.removeprefix(f"{index}. "),
            }
            for index, (step, report) in enumerate(
                zip(recipe["steps"], step_reports), start=1
            )
        ],
        "screenshot": str(final_screenshot) if final_screenshot is not None else None,
        "artifacts": [str(output_dir / artifact) for artifact in artifacts],
        "report": str(report_path),
    }


def _extract_table(
    page: Page, config: dict[str, Any], index: int
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    table_selector = _required(config, "selector", index, "extract-table")
    row_selector = str(config.get("row_selector", "tbody tr"))
    columns = config.get("columns")
    if not isinstance(columns, dict) or not columns:
        raise RecipeError(
            f"Step {index} extract-table requires a non-empty 'columns' mapping"
        )

    pagination = config.get("pagination", {})
    if not isinstance(pagination, dict):
        raise RecipeError(f"Step {index} extract-table 'pagination' must be a mapping")
    lazy_load = config.get("lazy_load", {})
    if isinstance(lazy_load, bool):
        lazy_load = {"scroll": lazy_load}
    if not isinstance(lazy_load, dict):
        raise RecipeError(
            f"Step {index} extract-table 'lazy_load' must be a mapping or boolean"
        )

    max_pages = _positive_int(
        pagination.get("max_pages", 1), "pagination.max_pages", index
    )
    next_selector = pagination.get("next")
    wait_ms = _nonnegative_int(
        pagination.get("wait_ms", 250), "pagination.wait_ms", index
    )
    scroll_enabled = bool(lazy_load.get("scroll", False))
    scroll_wait_ms = _nonnegative_int(
        lazy_load.get("wait_ms", 200), "lazy_load.wait_ms", index
    )
    max_scrolls = _positive_int(
        lazy_load.get("max_scrolls", 10), "lazy_load.max_scrolls", index
    )

    rows: list[dict[str, Any]] = []
    rows_seen = 0
    rows_skipped = 0
    pages_visited = 0

    for _ in range(max_pages):
        table = page.locator(str(table_selector)).first
        table.wait_for(state="attached")
        if scroll_enabled:
            _scroll_lazy_rows(page, table, row_selector, max_scrolls, scroll_wait_ms)

        page_rows = table.locator(row_selector).all()
        pages_visited += 1
        rows_seen += len(page_rows)
        for element in page_rows:
            row: dict[str, Any] = {}
            for field_name, field_source in columns.items():
                row[str(field_name)] = _table_cell_value(
                    element, field_source, index, str(field_name)
                )
            if all(value is None or not str(value).strip() for value in row.values()):
                rows_skipped += 1
                continue
            rows.append(row)

        if not next_selector or pages_visited >= max_pages:
            break
        next_button = page.locator(str(next_selector)).first
        if (
            next_button.count() == 0
            or not next_button.is_visible()
            or not next_button.is_enabled()
        ):
            break
        if next_button.get_attribute("aria-disabled") == "true":
            break
        next_button.click()
        if wait_ms:
            page.wait_for_timeout(wait_ms)
        wait_for = pagination.get("wait_for")
        if wait_for:
            page.locator(str(wait_for)).wait_for(state="visible")

    return rows, {
        "pages_visited": pages_visited,
        "rows_seen": rows_seen,
        "rows_extracted": len(rows),
        "rows_skipped": rows_skipped,
    }


def _table_cell_value(row: Any, source: Any, index: int, field_name: str) -> str | None:
    if isinstance(source, dict):
        selector = source.get("selector")
        attribute = source.get("attribute")
        if selector is None:
            raise RecipeError(
                f"Step {index} column {field_name!r} must define a 'selector'"
            )
        element = row.locator(str(selector)).first
        if element.count() == 0:
            return None
        if attribute:
            value = element.get_attribute(str(attribute))
        else:
            value = element.inner_text()
    elif source == "text":
        value = row.inner_text()
    elif isinstance(source, str):
        element = row.locator(source).first
        if element.count() == 0:
            return None
        value = element.inner_text()
    else:
        raise RecipeError(
            f"Step {index} column {field_name!r} must be a selector or mapping"
        )
    return value.strip() if isinstance(value, str) else value


def _scroll_lazy_rows(
    page: Page, table: Any, row_selector: str, max_scrolls: int, wait_ms: int
) -> None:
    unchanged_scrolls = 0
    previous_count = table.locator(row_selector).count()
    for _ in range(max_scrolls):
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        if wait_ms:
            page.wait_for_timeout(wait_ms)
        current_count = table.locator(row_selector).count()
        if current_count <= previous_count:
            unchanged_scrolls += 1
            if unchanged_scrolls >= 2:
                break
        else:
            unchanged_scrolls = 0
        previous_count = current_count


def _positive_int(value: Any, name: str, index: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise RecipeError(f"Step {index} {name} must be a positive integer") from exc
    if parsed < 1:
        raise RecipeError(f"Step {index} {name} must be a positive integer")
    return parsed


def _nonnegative_int(value: Any, name: str, index: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise RecipeError(
            f"Step {index} {name} must be a non-negative integer"
        ) from exc
    if parsed < 0:
        raise RecipeError(f"Step {index} {name} must be a non-negative integer")
    return parsed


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
                attribute = attribute.removeprefix("@")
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


def _write_rows(
    path: Path,
    rows: list[dict[str, Any]],
    output_format: str,
    fieldnames: list[str] | None = None,
) -> None:
    if output_format == "json":
        path.write_text(
            json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        return
    if fieldnames is None:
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
    extraction_stats: dict[str, dict[str, int]] | None = None,
    final_screenshot: Path | None = None,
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
    ]
    if extraction_stats:
        lines.extend(["## Extraction", ""])
        for name, stats in extraction_stats.items():
            lines.append(
                f"- {name}: {stats['rows_extracted']} rows extracted, "
                f"{stats['rows_skipped']} skipped, {stats['pages_visited']} page(s) visited"
            )
        lines.append("")
    if final_screenshot is not None:
        lines.extend(
            [
                "## Final page",
                "",
                f"![Final page screenshot]({final_screenshot.name})",
                "",
            ]
        )
    lines.extend(
        [
            "## Files",
            "",
            *(
                f"- [{Path(artifact).name}]({Path(artifact).name})"
                for artifact in artifacts
            ),
            "",
        ]
    )
    path.write_text("\n".join(lines), encoding="utf-8")


def _safe_name(value: str) -> str:
    name = Path(value).name
    return re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip(".-") or "artifact"


def _substitute_url(target: str, url: str | None) -> str:
    if url is None:
        return target
    return target.replace("{{url}}", url)


_PARAMETER = re.compile(r"\{\{param:([^\W\d][\w.-]*)\}\}")


def _substitute_params(value: Any, params: dict[str, Any], index: int) -> Any:
    """Replace ``{{param:name}}`` in recipe values, preserving non-string types."""
    if isinstance(value, dict):
        return {
            key: _substitute_params(item, params, index)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_substitute_params(item, params, index) for item in value]
    if not isinstance(value, str):
        return value

    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in params:
            raise RecipeError(
                f"Step {index} requires parameter {name!r}; pass it with --param {name}=value"
            )
        return str(params[name])

    return _PARAMETER.sub(replace, value)
