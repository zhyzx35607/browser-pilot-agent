"""Load and execute small Playwright browser recipes."""

from __future__ import annotations

import csv
from copy import deepcopy
import html
import json
import re
import shlex
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml
from playwright.sync_api import (
    Error as PlaywrightError,
    Page,
    TimeoutError as PlaywrightTimeoutError,
    sync_playwright,
)

from .browser_session import browser_profile_path
from .download_collector.command import unique_filename
from .page_change_report import PageChangeReport


class RecipeError(ValueError):
    """Raised when a recipe is malformed or contains an unsupported step."""


def load_recipe(path: str | Path) -> dict[str, Any]:
    """Read a YAML recipe and validate every step before browser startup."""
    recipe_path = Path(path)
    try:
        data = yaml.safe_load(recipe_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise RecipeError(f"配方文件 {recipe_path} 的 YAML 格式无效：{exc}") from exc

    if not isinstance(data, dict):
        raise RecipeError("配方内容必须是 YAML 映射")
    steps = data.get("steps")
    if not isinstance(steps, list) or not steps:
        raise RecipeError("配方必须包含非空的 'steps' 步骤列表")
    for index, step in enumerate(steps, start=1):
        if not isinstance(step, dict) or len(step) != 1:
            raise RecipeError(f"第 {index} 步必须且只能包含一个操作映射")
        action = next(iter(step))
        if not isinstance(action, str):
            raise RecipeError(f"第 {index} 步的操作名称必须是字符串")
        if action not in {
            "navigate",
            "fill",
            "upload",
            "select",
            "click",
            "wait-for",
            "assert",
            "extract",
            "extract-table",
            "screenshot",
        }:
            raise RecipeError(f"第 {index} 步包含不支持的操作 {action!r}")
        if not isinstance(step[action], dict):
            raise RecipeError(f"第 {index} 步的操作 {action!r} 必须对应一个映射")
        _validate_recipe_step(action, step[action], index)

    if "format" in data:
        _formats(data["format"])
    return data


def _validate_recipe_step(action: str, config: dict[str, Any], index: int) -> None:
    """Validate fields that would otherwise fail only after browser startup."""
    if action == "navigate":
        _recipe_required(config, "url", index, action)
        if not isinstance(config["url"], str):
            raise RecipeError(f"第 {index} 步 navigate 的 'url' 必须是字符串")
        wait_until = config.get("wait_until", "load")
        if not isinstance(wait_until, str) or wait_until not in {
            "commit", "domcontentloaded", "load", "networkidle"
        }:
            raise RecipeError(f"第 {index} 步 navigate 的 'wait_until' 无效")
    elif action in {"fill", "select"}:
        _recipe_target(config, index, action)
        _recipe_required(config, "value", index, action, allow_empty=action == "fill")
        if action == "select" and not isinstance(config["value"], (str, int, float, list)):
            raise RecipeError(f"第 {index} 步 select 的 'value' 必须是字符串或列表")
        if action == "select" and isinstance(config["value"], list) and not all(
            isinstance(value, (str, int, float)) for value in config["value"]
        ):
            raise RecipeError(f"第 {index} 步 select 的 'value' 列表只能包含标量")
    elif action == "upload":
        _recipe_target(config, index, action)
        files = config.get("files")
        if isinstance(files, str):
            valid_files = bool(files)
        elif isinstance(files, list):
            valid_files = bool(files) and all(
                isinstance(path, str) and bool(path) for path in files
            )
        else:
            valid_files = False
        if not valid_files:
            raise RecipeError(
                f"第 {index} 步 upload 的 'files' 必须是非空路径字符串或非空字符串列表"
            )
        _nonnegative_int(config.get("timeout", 30_000), "timeout", index)
    elif action in {"click", "wait-for"}:
        _recipe_required(config, "selector", index, action)
        _nonnegative_int(config.get("timeout", 30_000), "timeout", index)
        if action == "click" and not isinstance(config.get("expect_download", False), bool):
            raise RecipeError(f"第 {index} 步 click 的 'expect_download' 必须是布尔值")
        if action == "wait-for":
            state = config.get("state", "visible")
            if not isinstance(state, str) or state not in {
                "attached", "detached", "visible", "hidden"
            }:
                raise RecipeError(f"第 {index} 步 wait-for 的 'state' 无效")
            _nonnegative_int(config.get("timeout", 30_000), "timeout", index)
    elif action == "assert":
        _recipe_required(config, "selector", index, action)
        if not {"text", "value", "visible"}.intersection(config):
            raise RecipeError(
                f"第 {index} 步 assert 必须至少配置 'text'、'value' 或 'visible' 之一"
            )
    elif action == "extract":
        _recipe_required(config, "selector", index, action)
        fields = config.get("fields", {"text": "text", "href": {"attribute": "href"}})
        if not isinstance(fields, dict) or not fields:
            raise RecipeError(f"第 {index} 步 extract 的 'fields' 必须是非空映射")
        for field_name, source in fields.items():
            if isinstance(source, dict):
                if "attribute" in source:
                    _recipe_required(source, "attribute", index, f"extract 字段 {field_name!r}")
                elif "text" not in source:
                    raise RecipeError(
                        f"第 {index} 步的字段 {field_name!r} 必须配置 'attribute' 或 'text'"
                    )
            elif not isinstance(source, str):
                raise RecipeError(
                    f"第 {index} 步的字段 {field_name!r} 必须是字符串或映射"
                )
        _formats(config.get("format", "json"))
    elif action == "extract-table":
        _recipe_required(config, "selector", index, action)
        columns = config.get("columns")
        if not isinstance(columns, dict) or not columns:
            raise RecipeError(
                f"第 {index} 步 extract-table 必须配置非空的 'columns' 映射"
            )
        for field_name, source in columns.items():
            if isinstance(source, dict):
                _recipe_required(source, "selector", index, f"extract-table 列 {field_name!r}")
                if "attribute" in source and not isinstance(source["attribute"], str):
                    raise RecipeError(
                        f"第 {index} 步的列 {field_name!r} 的 'attribute' 必须是字符串"
                    )
            elif not isinstance(source, str):
                raise RecipeError(
                    f"第 {index} 步的列 {field_name!r} 必须是选择器字符串或映射"
                )
        _formats(config.get("format", "csv"))
        pagination = config.get("pagination", {})
        if not isinstance(pagination, dict):
            raise RecipeError(f"第 {index} 步 extract-table 的 'pagination' 必须是映射")
        _positive_int(pagination.get("max_pages", 1), "pagination.max_pages", index)
        _nonnegative_int(pagination.get("wait_ms", 250), "pagination.wait_ms", index)
        for key in ("next", "wait_for"):
            if key in pagination and not isinstance(pagination[key], str):
                raise RecipeError(
                    f"第 {index} 步 extract-table 的 pagination.{key} 必须是字符串"
                )
        lazy_load = config.get("lazy_load", {})
        if isinstance(lazy_load, bool):
            lazy_load = {"scroll": lazy_load}
        if not isinstance(lazy_load, dict):
            raise RecipeError(
                f"第 {index} 步 extract-table 的 'lazy_load' 必须是映射或布尔值"
            )
        if "scroll_selector" in lazy_load and (
            not isinstance(lazy_load["scroll_selector"], str)
            or not lazy_load["scroll_selector"].strip()
        ):
            raise RecipeError(
                f"第 {index} 步 extract-table 的 'lazy_load.scroll_selector' 必须是非空字符串"
            )
        _nonnegative_int(lazy_load.get("wait_ms", 200), "lazy_load.wait_ms", index)
        _positive_int(lazy_load.get("max_scrolls", 10), "lazy_load.max_scrolls", index)
    elif action == "screenshot":
        if "name" in config and not isinstance(config["name"], str):
            raise RecipeError(f"第 {index} 步 screenshot 的 'name' 必须是字符串")


def _recipe_required(
    config: dict[str, Any],
    key: str,
    index: int,
    action: str,
    *,
    allow_empty: bool = False,
) -> Any:
    value = config.get(key)
    if value is None or (value == "" and not allow_empty):
        raise RecipeError(f"第 {index} 步 {action} 必须配置 {key!r}")
    return value


def run_recipe(
    recipe_path: str | Path,
    url: str | None = None,
    out: str | Path = "results",
    headed: bool = False,
    output_file: str | Path | None = None,
    output_sidecars: bool = True,
    session: str | None = None,
    storage_state_file: str | Path | None = None,
    profile: str | Path | None = None,
    params: dict[str, Any] | None = None,
    rerun_command: str | None = None,
    review: bool = False,
    page_change_report_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Run a recipe and save extraction files, screenshots, and a Markdown report."""
    recipe_file = Path(recipe_path).expanduser()
    output_dir = Path(out)
    page_change_output_dir = (
        Path(page_change_report_dir).expanduser().resolve()
        if page_change_report_dir is not None
        else None
    )
    if (
        page_change_output_dir is not None
        and page_change_output_dir == output_dir.expanduser().resolve()
    ):
        raise RecipeError("页面变化报告目录不能与运行报告目录相同，请指定独立目录")
    output_dir.mkdir(parents=True, exist_ok=True)
    run_id = uuid.uuid4().hex
    started = datetime.now(timezone.utc)
    recipe_name = recipe_file.stem
    current_url = ""
    page_title = ""
    recipe: dict[str, Any]
    recipe_template: dict[str, Any] | None = None
    resolved_steps: list[dict[str, Any]] = []
    preflight_steps: list[dict[str, Any]] = []
    try:
        recipe = load_recipe(recipe_file)
        recipe_name = str(recipe.get("name") or recipe_file.stem)
        recipe_template = deepcopy(recipe)
        first_navigation = True
        for index, step in enumerate(recipe["steps"], start=1):
            action, raw_config = next(iter(step.items()))
            try:
                config = _substitute_params(raw_config, params or {}, index)
            except RecipeError as exc:
                exc.failure_recipe_name = recipe_name
                exc.failure_step = index
                exc.failure_action = action
                exc.failure_target = _failure_target(action, raw_config)
                preflight_steps = [
                    {
                        "step": pending_index,
                        "action": pending_action,
                        "status": "failed" if pending_index == index else "pending",
                        "target": _failure_target(pending_action, pending_config),
                        "artifacts": [],
                        **({"error": str(exc)} if pending_index == index else {}),
                    }
                    for pending_index, pending_step in enumerate(recipe["steps"], start=1)
                    for pending_action, pending_config in [next(iter(pending_step.items()))]
                ]
                raise
            if action == "navigate":
                original_target = str(config.get("url", ""))
                target = _substitute_url(original_target, url)
                if url and first_navigation and "{{url}}" not in original_target:
                    target = url
                config["url"] = target
                recipe_template["steps"][index - 1][action]["url"] = target
                first_navigation = False
            resolved_steps.append({action: config})
    except Exception as exc:
        finished = datetime.now(timezone.utc)
        record_path, _, _ = _write_run_record(
            output_dir=output_dir,
            run_id=run_id,
            recipe_name=recipe_name,
            recipe_path=recipe_file,
            status="failed",
            started=started,
            finished=finished,
            page_title=page_title,
            page_url=current_url,
            step_records=preflight_steps,
            artifacts=[],
            downloads=[],
            download_failures=[],
            report_path=None,
            screenshot_path=None,
            error=exc,
            rerun_command=None,
            profile=profile,
            recipe_template=recipe_template,
        )
        setattr(exc, "failure_run_id", run_id)
        setattr(exc, "failure_record_path", record_path)
        raise
    executed_recipe = deepcopy(recipe)
    executed_recipe["steps"] = []
    extracted: dict[str, list[dict[str, Any]]] = {}
    extraction_stats: dict[str, dict[str, int]] = {}
    extraction_counts: dict[str, dict[str, int]] = {}
    artifacts: list[str] = []
    downloads: list[dict[str, Any]] = []
    download_failures: list[dict[str, Any]] = []
    reserved_download_paths: set[Path] = set()
    current_step_record: dict[str, Any] | None = None
    page_change_report = (
        PageChangeReport(page_change_report_dir)
        if page_change_report_dir is not None
        else None
    )
    final_screenshot: Path | None = None
    screenshots_to_capture: list[Path] = []
    step_reports: list[str] = []
    step_records: list[dict[str, Any]] = []
    completed_actions: list[str] = []

    table_steps = [
        step["extract-table"] for step in recipe["steps"] if "extract-table" in step
    ]
    if output_file is not None and len(table_steps) != 1:
        raise RecipeError("extract --out 必须对应且只对应一个 extract-table 步骤")
    requested_output = (
        Path(output_file).expanduser().resolve() if output_file is not None else None
    )
    requested_format: str | None = None
    if requested_output is not None:
        requested_format = requested_output.suffix.lower().lstrip(".")
        if requested_format not in {"csv", "json"}:
            raise RecipeError("提取结果文件扩展名必须是 .csv 或 .json")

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

    def record_download(download: Any) -> None:
        nonlocal current_step_record
        path = _reserve_download_path(
            output_dir,
            str(download.suggested_filename),
            reserved_download_paths,
        )
        reserved_download_paths.add(path)
        try:
            download.save_as(str(path))
            download_record = {
                "filename": path.name,
                "path": str(path.resolve()),
                "bytes": path.stat().st_size,
                "status": "completed",
            }
            downloads.append(download_record)
            artifacts.append(str(path))
            if current_step_record is not None:
                current_step_record["artifacts"].append(str(path))
        except Exception:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
            record_download_failure(path.name, "download failed")
        finally:
            reserved_download_paths.discard(path)

    def record_download_failure(filename: str | None, error: str) -> None:
        download_failures.append(
            {"filename": filename, "status": "failed", "error": error}
        )

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=not headed)
        try:
            context = (
                browser.new_context(storage_state=storage_state)
                if storage_state is not None
                else browser.new_context()
            )
            try:
                context.on("page", lambda download_page: download_page.on("download", record_download))
                page = context.new_page()
                failure_step = None
                failure_action = None
                failure_target = None
                if page_change_report is not None:
                    page_change_report.capture_before(page)
                try:
                    for index, step in enumerate(resolved_steps, start=1):
                        action, raw_config = next(iter(step.items()))
                        failure_step = index
                        failure_action = action
                        failure_target = _failure_target(action, raw_config)
                        step_records.append(
                            {
                                "step": index,
                                "action": action,
                                "status": "running",
                                "target": failure_target,
                                "artifacts": [],
                            }
                        )
                        current_step_record = step_records[-1]
                        config = raw_config
                        failure_target = _failure_target(action, config)
                        step_records[-1]["target"] = failure_target
                        if action == "navigate":
                            target = str(config.get("url", ""))
                            if not target:
                                raise RecipeError(f"第 {index} 步 navigate 必须配置 'url'")
                            failure_target = target
                        executed_recipe["steps"].append({action: deepcopy(config)})
                        step_records[-1]["target"] = failure_target
                        if action == "navigate":
                            page.goto(target, wait_until=str(config.get("wait_until", "load")))
                            current_url = page.url
                            step_reports.append(f"{index}. Navigated to {current_url}")
                        elif action == "fill":
                            target_kind, target = _recipe_target(config, index, action)
                            if "value" not in config or config["value"] is None:
                                raise RecipeError(f"第 {index} 步 fill 必须配置 'value'")
                            value = config["value"]
                            _input_target_locator(page, target_kind, target).fill(
                                str(value)
                            )
                            step_reports.append(
                                f"{index}. Filled {_target_description(target_kind, target)}"
                            )
                        elif action == "upload":
                            target_kind, target = _recipe_target(config, index, action)
                            files = config["files"]
                            file_names = [files] if isinstance(files, str) else files
                            recipe_dir = recipe_file.resolve().parent
                            file_paths = [
                                candidate.resolve()
                                if (candidate := Path(file_name).expanduser()).is_absolute()
                                else (recipe_dir / candidate).resolve()
                                for file_name in file_names
                            ]
                            for file_path in file_paths:
                                if not file_path.is_file():
                                    raise RecipeError(
                                        f"第 {index} 步 upload 的文件不存在或不是普通文件：{file_path}；"
                                        "请检查 files 中的路径；相对路径以配方目录为基准，"
                                        "不能指定目录或通配符。"
                                    )
                            locator = (
                                page.get_by_label(target, exact=True)
                                if target_kind == "label"
                                else page.locator(target)
                            )
                            description = _target_description(target_kind, target)
                            control_count = locator.count()
                            if control_count == 0:
                                try:
                                    locator.first.wait_for(
                                        state="attached",
                                        timeout=int(config.get("timeout", 30_000)),
                                    )
                                except PlaywrightTimeoutError as exc:
                                    raise RecipeError(
                                        f"第 {index} 步 upload 未找到文件控件 {description}；"
                                        "请检查 label/selector 是否正确，"
                                        "必要时先用 wait-for 等待控件出现。"
                                    ) from exc
                                control_count = locator.count()
                            if control_count != 1:
                                raise RecipeError(
                                    f"第 {index} 步 upload 的目标 {description} "
                                    f"匹配 {control_count} 个元素，不是可用的唯一文件控件；"
                                    "请调整 label/selector，使其只匹配一个 "
                                    '<input type="file">。'
                                )
                            is_file_input = locator.evaluate(
                                "element => element instanceof HTMLInputElement "
                                "&& element.type === 'file'"
                            )
                            if not is_file_input:
                                raise RecipeError(
                                    f"第 {index} 步 upload 的目标 {description} "
                                    "不是可用的唯一文件控件；请将 label/selector "
                                    '定位到 <input type="file">。'
                                )
                            allows_multiple = locator.evaluate("element => element.multiple")
                            if len(file_paths) > 1 and not allows_multiple:
                                raise RecipeError(
                                    f"第 {index} 步 upload 的目标 {description} "
                                    "不支持多个文件；请使用带 multiple 属性的 "
                                    '<input type="file">。'
                                )
                            try:
                                locator.set_input_files(
                                    [str(file_path) for file_path in file_paths],
                                    timeout=int(config.get("timeout", 30_000)),
                                )
                            except PlaywrightTimeoutError as exc:
                                raise RecipeError(
                                    f"第 {index} 步 upload 未找到文件控件 {description}；"
                                    "请检查 label/selector 是否正确，"
                                    "必要时先用 wait-for 等待控件出现。"
                                ) from exc
                            except PlaywrightError as exc:
                                raise RecipeError(
                                    f"第 {index} 步 upload 的目标 {description} "
                                    '不是可用的 <input type="file">；请检查目标和文件权限。'
                                ) from exc
                            step_reports.append(
                                f"{index}. Delivered {len(file_paths)} file(s) to "
                                f"{description}; website receipt not confirmed"
                            )
                        elif action == "select":
                            target_kind, target = _recipe_target(config, index, action)
                            if "value" not in config or config["value"] is None:
                                raise RecipeError(f"第 {index} 步 select 必须配置 'value'")
                            value = config["value"]
                            option = (
                                [str(item) for item in value]
                                if isinstance(value, list)
                                else str(value)
                            )
                            _input_target_locator(page, target_kind, target).select_option(
                                option
                            )
                            step_reports.append(
                                f"{index}. Selected {value} in "
                                f"{_target_description(target_kind, target)}"
                            )
                        elif action == "click":
                            selector = _required(config, "selector", index, action)
                            locator = page.locator(str(selector))
                            timeout = int(config.get("timeout", 30_000))
                            if config.get("expect_download", False):
                                click_completed = False
                                try:
                                    with page.expect_download(timeout=timeout):
                                        locator.click(timeout=timeout)
                                        click_completed = True
                                except PlaywrightTimeoutError:
                                    if click_completed:
                                        record_download_failure(
                                            None, "download did not start"
                                        )
                                    raise
                            else:
                                locator.click(timeout=timeout)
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
                                step_records[-1]["artifacts"].append(str(path))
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
                                step_records[-1]["artifacts"].append(str(path))

                            if requested_output is not None and output_sidecars:
                                screenshot_path = requested_output.with_suffix(".png")
                                artifacts.append(str(screenshot_path))
                            else:
                                screenshot_path = output_dir / f"{_safe_name(name)}-final.png"
                                artifacts.append(screenshot_path.name)
                            screenshots_to_capture.append(screenshot_path)
                            final_screenshot = screenshot_path
                            step_records[-1]["screenshot"] = str(screenshot_path)
                            step_records[-1]["artifacts"].append(str(screenshot_path))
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
                            step_records[-1]["screenshot"] = str(path)
                            step_records[-1]["artifacts"].append(str(path))
                            step_reports.append(f"{index}. Saved screenshot {path.name}")
                        completed_actions.append(action)
                        step_records[-1]["status"] = "success"
                        step_records[-1]["result"] = step_reports[-1].removeprefix(
                            f"{index}. "
                        )
                    current_url = page.url
                    try:
                        page_title = page.title()
                    except Exception:
                        page_title = ""
                    for screenshot_path in screenshots_to_capture:
                        screenshot_path.parent.mkdir(parents=True, exist_ok=True)
                        page.screenshot(path=str(screenshot_path), full_page=True)
                    if page_change_report is not None:
                        artifacts.extend(
                            str(path)
                            for path in page_change_report.finish(
                                page, status="success"
                            )
                        )
                    if review:
                        print(
                            "请检查当前浏览器页面；检查完成后按 Enter 键继续。",
                            flush=True,
                        )
                        try:
                            input()
                        except EOFError:
                            pass
                except Exception as exc:
                    try:
                        current_url = page.url or current_url
                    except Exception:
                        pass
                    try:
                        page_title = page.title()
                    except Exception:
                        page_title = ""
                    if page_change_report is not None:
                        try:
                            artifacts.extend(
                                str(path)
                                for path in page_change_report.finish(
                                    page, status="failed", error=str(exc)
                                )
                            )
                        except Exception:
                            pass
                    for record in step_records:
                        if record.get("status") == "running":
                            record["status"] = "failed"
                            record["error"] = str(exc)
                    for pending_index in range(len(step_records) + 1, len(recipe["steps"]) + 1):
                        pending_step = recipe["steps"][pending_index - 1]
                        pending_action = next(iter(pending_step))
                        step_records.append(
                            {
                                "step": pending_index,
                                "action": pending_action,
                                "status": "pending",
                                "target": _failure_target(
                                    pending_action, pending_step[pending_action]
                                ),
                            }
                        )
                    exc.failure_recipe_name = recipe_name
                    exc.failure_step = failure_step
                    exc.failure_action = failure_action
                    exc.failure_target = failure_target
                    try:
                        suggested_rerun = rerun_command or _suggest_rerun_command(
                            recipe_path,
                            out,
                            url,
                            headed,
                            output_file,
                            session,
                            storage_state_file,
                            profile,
                            params,
                        )
                        suggested_rerun, redacted_params = _redact_rerun_command(
                            suggested_rerun
                        )
                        exc.failure_rerun_command = suggested_rerun
                        report_path, screenshot_path = _write_failure_evidence(
                            page,
                            output_dir,
                            recipe_name,
                            recipe_path,
                            current_url,
                            failure_step,
                            failure_action,
                            failure_target,
                            exc,
                            step_reports,
                            completed_actions,
                            suggested_rerun,
                            redacted_params,
                            downloads,
                            download_failures,
                        )
                        exc.failure_report_path = report_path
                        exc.failure_screenshot_path = screenshot_path
                        if failure_step and failure_step <= len(step_records):
                            failed_record = step_records[failure_step - 1]
                            if report_path is not None:
                                failed_record["artifacts"].append(str(report_path))
                            if screenshot_path is not None:
                                failed_record["screenshot"] = str(screenshot_path)
                                failed_record["artifacts"].append(str(screenshot_path))
                    except Exception:
                        pass
                    finished = datetime.now(timezone.utc)
                    record_path, _, _ = _write_run_record(
                        output_dir=output_dir,
                        run_id=run_id,
                        recipe_name=recipe_name,
                        recipe_path=recipe_file,
                        status="failed",
                        started=started,
                        finished=finished,
                        page_title=page_title,
                        page_url=current_url,
                        step_records=step_records,
                        artifacts=_failure_artifacts(
                            getattr(exc, "failure_report_path", None),
                            getattr(exc, "failure_screenshot_path", None),
                            artifacts,
                        ),
                        downloads=downloads,
                        download_failures=download_failures,
                        report_path=getattr(exc, "failure_report_path", None),
                        screenshot_path=getattr(exc, "failure_screenshot_path", None),
                        error=exc,
                        rerun_command=getattr(exc, "failure_rerun_command", None),
                        profile=profile,
                        executed_recipe=executed_recipe,
                        recipe_template=recipe_template,
                    )
                    exc.failure_run_id = run_id
                    exc.failure_record_path = record_path
                    raise
            finally:
                context.close()
        finally:
            browser.close()

    finished = datetime.now(timezone.utc)
    report_path = (
        requested_output.with_suffix(".report.md")
        if requested_output is not None and output_sidecars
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
        downloads,
        download_failures,
    )
    record_path, _, _ = _write_run_record(
        output_dir=output_dir,
        run_id=run_id,
        recipe_name=recipe_name,
        recipe_path=recipe_file,
        status="success",
        started=started,
        finished=finished,
        page_title=page_title,
        page_url=current_url,
        step_records=step_records,
        artifacts=[*artifacts, str(report_path)],
        downloads=downloads,
        download_failures=download_failures,
        report_path=report_path,
        screenshot_path=final_screenshot,
        error=None,
        rerun_command=rerun_command,
        profile=profile,
        executed_recipe=executed_recipe,
        recipe_template=recipe_template,
    )
    return {
        "run_id": run_id,
        "recipe_status": "success",
        "run_record": str(record_path),
        "recipe": recipe_name,
        "url": current_url,
        "extracted": extracted,
        "extraction_stats": extraction_stats,
        "extraction_counts": extraction_counts,
        "downloads": downloads,
        "download_failures": download_failures,
        "download_status": _download_status(downloads, download_failures),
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
        "page_change_report": (
            str(page_change_report.output_dir)
            if page_change_report is not None
            else None
        ),
    }


def _write_run_record(
    *,
    output_dir: Path,
    run_id: str,
    recipe_name: str,
    recipe_path: Path,
    status: str,
    started: datetime,
    finished: datetime,
    page_title: str,
    page_url: str,
    step_records: list[dict[str, Any]],
    artifacts: list[str | Path],
    downloads: list[dict[str, Any]],
    download_failures: list[dict[str, Any]],
    report_path: Path | None,
    screenshot_path: Path | None,
    error: Exception | None,
    rerun_command: str | None,
    profile: str | Path | None,
    executed_recipe: dict[str, Any] | None = None,
    recipe_template: dict[str, Any] | None = None,
) -> tuple[Path, Path | None, Path | None]:
    """Persist a run record and archive its files alongside the record."""
    run_directory = output_dir / "runs" / run_id
    record_directories = [run_directory]
    if profile is not None:
        from .browser_session import browser_profile_path

        record_directories.append(
            browser_profile_path(profile) / "run_history" / run_id
        )

    artifact_values: list[str | Path] = [*artifacts]
    artifact_values.extend(
        value
        for value in (report_path, screenshot_path)
        if value is not None
    )
    for step in step_records:
        step_artifacts = step.get("artifacts")
        if isinstance(step_artifacts, list):
            artifact_values.extend(
                value for value in step_artifacts if isinstance(value, (str, Path))
            )
        step_screenshot = step.get("screenshot")
        if isinstance(step_screenshot, (str, Path)):
            artifact_values.append(step_screenshot)

    artifact_sources: list[Path] = []
    seen_sources: set[Path] = set()
    for value in artifact_values:
        source = _resolve_run_artifact(value, output_dir)
        if source is None or source in seen_sources:
            continue
        seen_sources.add(source)
        artifact_sources.append(source)

    artifact_names: dict[Path, str] = {}
    used_names = {"run.json"}
    for source in artifact_sources:
        name = source.name or "artifact"
        if name in used_names:
            stem = source.stem or "artifact"
            suffix = source.suffix
            index = 2
            while f"{stem}-{index}{suffix}" in used_names:
                index += 1
            name = f"{stem}-{index}{suffix}"
        used_names.add(name)
        artifact_names[source] = name

    for directory in record_directories:
        directory.mkdir(parents=True, exist_ok=True)
        for source, name in artifact_names.items():
            shutil.copy2(source, directory / name)

    def archived_reference(value: object) -> str | None:
        if not isinstance(value, (str, Path)):
            return None
        source = _resolve_run_artifact(value, output_dir)
        if source is None:
            return None
        return artifact_names.get(source)

    stored_steps: list[dict[str, Any]] = []
    for step in step_records:
        stored_step = dict(step)
        step_artifacts = step.get("artifacts")
        if isinstance(step_artifacts, list):
            stored_step["artifacts"] = [
                reference
                for value in step_artifacts
                if (reference := archived_reference(value)) is not None
            ]
        screenshot_reference = archived_reference(step.get("screenshot"))
        if screenshot_reference is not None:
            stored_step["screenshot"] = screenshot_reference
        else:
            stored_step.pop("screenshot", None)
        stored_steps.append(stored_step)

    record = {
        "run_id": run_id,
        "recipe": recipe_name,
        "recipe_path": str(recipe_path),
        "status": status,
        "recipe_status": status,
        "started_at": started.isoformat(),
        "finished_at": finished.isoformat(),
        "page_title": page_title,
        "url": page_url,
        "steps": stored_steps,
        "artifacts": list(artifact_names.values()),
        "downloads": [
            {
                **download,
                "path": archived_reference(download.get("path")),
            }
            for download in downloads
        ],
        "download_failures": [dict(failure) for failure in download_failures],
        "download_status": _download_status(downloads, download_failures),
        "report": archived_reference(report_path),
        "screenshot": archived_reference(screenshot_path),
        "error": str(error) if error is not None else None,
        "rerun_command": rerun_command,
    }
    if executed_recipe is not None:
        record["executed_recipe"] = executed_recipe
    if recipe_template is not None:
        record["recipe_template"] = recipe_template
    if error is not None:
        record.update(
            {
                "failure_step": getattr(error, "failure_step", None),
                "failure_action": getattr(error, "failure_action", None),
                "failure_target": getattr(error, "failure_target", None),
            }
        )

    record_path = run_directory / "run.json"
    serialized_record = json.dumps(record, ensure_ascii=False, indent=2) + "\n"
    for directory in record_directories:
        (directory / "run.json").write_text(serialized_record, encoding="utf-8")

    return (
        record_path,
        record_path.parent / record["report"] if record["report"] else None,
        record_path.parent / record["screenshot"] if record["screenshot"] else None,
    )


def _download_status(
    downloads: list[dict[str, Any]],
    download_failures: list[dict[str, Any]],
) -> str:
    if downloads and download_failures:
        return "partial"
    if downloads:
        return "completed"
    if download_failures:
        return "failed"
    return "none"


def _reserve_download_path(
    output_dir: Path,
    suggested_filename: str,
    reserved_paths: set[Path],
) -> Path:
    path = unique_filename(output_dir, suggested_filename)
    if path not in reserved_paths:
        return path

    stem, suffix = path.stem, path.suffix
    index = 2
    while True:
        candidate = output_dir / f"{stem}_{index}{suffix}"
        if not candidate.exists() and candidate not in reserved_paths:
            return candidate
        index += 1


def _resolve_run_artifact(value: str | Path, output_dir: Path) -> Path | None:
    raw_path = Path(value).expanduser()
    if raw_path.is_absolute():
        candidate = raw_path
    else:
        resolved_raw_path = raw_path.resolve()
        resolved_output_dir = output_dir.resolve()
        if resolved_raw_path.is_relative_to(resolved_output_dir):
            candidate = raw_path
        elif (output_dir / raw_path).is_file():
            candidate = output_dir / raw_path
        else:
            candidate = raw_path
    try:
        resolved_candidate = candidate.resolve()
    except (OSError, RuntimeError):
        return None
    return resolved_candidate if resolved_candidate.is_file() else None


def _failure_artifacts(
    report_path: Path | None,
    screenshot_path: Path | None,
    artifacts: list[str],
) -> list[str | Path]:
    return [
        *artifacts,
        *(path for path in (report_path, screenshot_path) if path is not None),
    ]


def _extract_table(
    page: Page, config: dict[str, Any], index: int
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    table_selector = _required(config, "selector", index, "extract-table")
    row_selector = str(config.get("row_selector", "tbody tr"))
    columns = config.get("columns")
    if not isinstance(columns, dict) or not columns:
        raise RecipeError(
            f"第 {index} 步 extract-table 必须配置非空的 'columns' 映射"
        )

    pagination = config.get("pagination", {})
    if not isinstance(pagination, dict):
        raise RecipeError(f"第 {index} 步 extract-table 的 'pagination' 必须是映射")
    lazy_load = config.get("lazy_load", {})
    if isinstance(lazy_load, bool):
        lazy_load = {"scroll": lazy_load}
    if not isinstance(lazy_load, dict):
        raise RecipeError(
            f"第 {index} 步 extract-table 的 'lazy_load' 必须是映射或布尔值"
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
    scroll_selector = lazy_load.get("scroll_selector")

    rows: list[dict[str, Any]] = []
    rows_seen = 0
    rows_skipped = 0
    pages_visited = 0

    for _ in range(max_pages):
        table = page.locator(str(table_selector)).first
        table.wait_for(state="attached")
        if scroll_enabled:
            _scroll_lazy_rows(
                page,
                table,
                row_selector,
                max_scrolls,
                scroll_wait_ms,
                scroll_selector,
            )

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
                f"第 {index} 步的列 {field_name!r} 必须配置 'selector'"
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
            f"第 {index} 步的列 {field_name!r} 必须配置选择器字符串或映射"
        )
    return value.strip() if isinstance(value, str) else value


def _scroll_lazy_rows(
    page: Page,
    table: Any,
    row_selector: str,
    max_scrolls: int,
    wait_ms: int,
    scroll_selector: str | None = None,
) -> None:
    unchanged_scrolls = 0
    previous_count = table.locator(row_selector).count()
    scroll_container = None
    if scroll_selector is not None:
        scroll_container = page.locator(scroll_selector).first
        if scroll_container.count() == 0:
            raise RecipeError(f"懒加载滚动容器 {scroll_selector!r} 不存在")
    for _ in range(max_scrolls):
        if scroll_container is None:
            page.evaluate(
                """async () => {
                    window.scrollTo(0, document.body.scrollHeight);
                    await new Promise(requestAnimationFrame);
                    await new Promise(requestAnimationFrame);
                }"""
            )
        else:
            scroll_container.evaluate(
                """async element => {
                element.scrollTop = element.scrollHeight;
                await new Promise(requestAnimationFrame);
                await new Promise(requestAnimationFrame);
            }"""
            )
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
        raise RecipeError(f"第 {index} 步的 {name} 必须是正整数") from exc
    if parsed < 1:
        raise RecipeError(f"第 {index} 步的 {name} 必须是正整数")
    return parsed


def _nonnegative_int(value: Any, name: str, index: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise RecipeError(
            f"第 {index} 步的 {name} 必须是非负整数"
        ) from exc
    if parsed < 0:
        raise RecipeError(f"第 {index} 步的 {name} 必须是非负整数")
    return parsed


def _extract(page: Page, config: dict[str, Any], index: int) -> list[dict[str, Any]]:
    selector = _required(config, "selector", index, "extract")
    elements = page.locator(str(selector)).all()
    fields = config.get("fields")
    if fields is None:
        fields = {"text": "text", "href": {"attribute": "href"}}
    if not isinstance(fields, dict):
        raise RecipeError(f"第 {index} 步 extract 的 'fields' 必须是映射")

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
                        f"第 {index} 步的字段 {field_name!r} 必须配置 'attribute' 或 'text'"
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
                f"第 {index} 步断言失败：{selector!r} 的文本应{('包含' if contains else '等于')} {expected!r}，实际为 {actual!r}"
            )
        descriptions.append(f"text of {selector} is {expected!r}")
        checked += 1

    if "value" in config:
        expected = str(config["value"])
        actual = locator.input_value()
        if actual != expected:
            raise RecipeError(
                f"第 {index} 步断言失败：{selector!r} 的值应等于 {expected!r}，实际为 {actual!r}"
            )
        descriptions.append(f"value of {selector} is {expected!r}")
        checked += 1

    if "visible" in config:
        expected_visible = bool(config["visible"])
        actual_visible = locator.is_visible()
        if actual_visible != expected_visible:
            raise RecipeError(
                f"第 {index} 步断言失败：{selector!r} 的可见状态应为 {expected_visible}，实际为 {actual_visible}"
            )
        descriptions.append(f"{selector} visible={expected_visible}")
        checked += 1

    if not checked:
        raise RecipeError(
            f"第 {index} 步 assert 必须至少配置 'text'、'value' 或 'visible' 之一"
        )
    return ", ".join(descriptions)


def _required(config: dict[str, Any], key: str, index: int, action: str) -> Any:
    value = config.get(key)
    if value is None or value == "":
        raise RecipeError(f"第 {index} 步 {action} 必须配置 {key!r}")
    return value


def _recipe_target(
    config: dict[str, Any], index: int, action: str
) -> tuple[str, str]:
    target_keys = [key for key in ("label", "selector") if key in config]
    if len(target_keys) != 1:
        raise RecipeError(
            f"第 {index} 步 {action} 必须且只能配置 'label' 或 'selector' 之一"
        )
    target_key = target_keys[0]
    target = _recipe_required(config, target_key, index, action)
    if not isinstance(target, str):
        raise RecipeError(f"第 {index} 步 {action} 的 {target_key!r} 必须是字符串")
    return target_key, target


def _input_target_locator(page: Page, target_kind: str, target: str) -> Any:
    if target_kind == "label":
        return page.get_by_label(target)
    return page.locator(target)


def _target_description(target_kind: str, target: str) -> str:
    return target if target_kind == "selector" else f"label {target!r}"


def _formats(value: Any) -> list[str]:
    formats = [value] if isinstance(value, str) else value
    if not isinstance(formats, list) or not formats:
        raise RecipeError("提取格式必须是 'json'、'csv'、'both' 或格式列表")
    if formats == ["both"]:
        return ["json", "csv"]
    normalized = [str(item).lower() for item in formats]
    if any(item not in {"json", "csv"} for item in normalized):
        raise RecipeError("提取格式只能包含 'json' 和/或 'csv'")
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


def _write_failure_evidence(
    page: Page,
    output_dir: Path,
    recipe_name: str,
    recipe_path: str | Path,
    current_url: str,
    failed_step: int | None,
    failed_action: str | None,
    failed_target: str | None,
    error: Exception,
    completed_steps: list[str],
    completed_actions: list[str],
    rerun_command: str,
    redacted_params: bool = False,
    downloads: list[dict[str, Any]] | None = None,
    download_failures: list[dict[str, Any]] | None = None,
) -> tuple[Path | None, Path | None]:
    screenshot_path = output_dir / "failure.png"
    screenshot_saved = False
    page_url = current_url
    try:
        page_url = page.url or page_url
    except Exception:
        pass
    try:
        page.screenshot(path=str(screenshot_path), full_page=True)
        screenshot_saved = True
    except Exception:
        try:
            screenshot_path.unlink(missing_ok=True)
        except OSError:
            pass

    lines = [
        f"# 配方执行失败：{recipe_name}",
        "",
        "- 状态：失败",
        f"- 配方名称：{recipe_name}",
        "- 配方文件：" + str(recipe_path),
        f"- 当前网址：{page_url or '（尚未打开网页）'}",
        f"- 失败步骤：第 {failed_step} 步（{_failure_action_label(failed_action or '')}）"
        if failed_step is not None
        else "- 失败步骤：启动或首步之前",
        f"- 失败目标：{failed_target or '（未识别）'}",
        f"- 原始错误：{error}",
        f"- 失败截图：{screenshot_path if screenshot_saved else '（截图未能保存）'}",
        "",
        "## 修正后手动重新运行",
        "",
        "请先修正配方并确认已完成步骤的影响，再执行以下命令；程序不会自动重放可能提交数据的步骤。",
        "",
        *(
            ["以下敏感参数值已隐藏，请在重试前将 `REPLACE_ME` 替换为实际值。", ""]
            if redacted_params
            else []
        ),
        "```sh",
        rerun_command,
        "```",
        "",
        "## 已完成步骤",
        "",
        *(
            f"- 第 {step.split('.', 1)[0]} 步（{_failure_action_label(action)}）："
            f"{_failure_step_description(action, step)}"
            for action, step in zip(completed_actions, completed_steps)
        ),
        "",
    ]
    if downloads or download_failures:
        lines.extend(
            _download_report_lines(downloads or [], download_failures or [], chinese=True)
        )
    if screenshot_saved:
        lines.extend(["![失败现场截图](failure.png)", ""])
    try:
        report_path = output_dir / "failure.report.md"
        report_path.write_text("\n".join(lines), encoding="utf-8")
    except OSError:
        report_path = None
    return report_path, screenshot_path if screenshot_saved else None


def _failure_action_label(action: str) -> str:
    return {
        "navigate": "导航",
        "fill": "填写",
        "upload": "上传文件",
        "select": "选择",
        "click": "点击",
        "wait-for": "等待",
        "assert": "断言",
        "extract": "提取",
        "extract-table": "提取表格",
        "screenshot": "截图",
    }.get(action, action)


def _failure_step_description(action: str, step: str) -> str:
    _, _, detail = step.partition(". ")
    if action == "navigate":
        return detail.replace("Navigated to ", "已导航至 ", 1)
    if action == "fill":
        return detail.replace("Filled ", "已填写元素 ", 1)
    if action == "upload":
        match = re.match(
            r"(?:Delivered|Uploaded) (\d+) file\(s\) to (.+?)(?:; website receipt not confirmed)?$",
            detail,
        )
        if match:
            count, target = match.groups()
            return f"已将 {count} 个文件交给文件控件 {target}；尚未确认网站接收"
        return "文件已交给文件控件；尚未确认网站接收"
    if action == "select":
        _, separator, selector = detail.rpartition(" in ")
        return f"已在元素 {selector} 中选择选项" if separator else "已完成选项选择"
    if action == "click":
        return detail.replace("Clicked ", "已点击元素 ", 1)
    if action == "wait-for":
        prefix = "Waited for "
        if detail.startswith(prefix):
            selector, separator, state = detail[len(prefix):].rpartition(" (")
            if separator and state.endswith(")"):
                state = state[:-1]
                state_label = {
                    "attached": "已挂载",
                    "detached": "已卸载",
                    "visible": "可见",
                    "hidden": "隐藏",
                }.get(state, state)
                return f"已等待元素 {selector}，直至其状态为“{state_label}”"
        return "已完成等待操作"
    if action == "assert":
        return "已通过断言"
    if action == "extract":
        match = re.match(r"Extracted (\d+) rows as (.+)", detail)
        if match:
            return f"已提取 {match.group(1)} 行，格式为 {match.group(2)}"
        return "已完成数据提取"
    if action == "extract-table":
        match = re.match(
            r"Extracted (\d+) rows from (\d+) page\(s\), skipped (\d+) empty rows",
            detail,
        )
        if match:
            rows, pages, skipped = match.groups()
            return f"已从 {pages} 个页面提取 {rows} 行，跳过 {skipped} 行空记录"
        return "已完成表格提取"
    if action == "screenshot":
        return detail.replace("Saved screenshot ", "已保存截图：", 1)
    return "操作已完成"


def _redact_rerun_command(command: str) -> tuple[str, bool]:
    try:
        arguments = shlex.split(command)
    except ValueError:
        return command, False

    redacted = False
    index = 0
    while index < len(arguments):
        if arguments[index] in {"--var", "--param"} and index + 1 < len(arguments):
            arguments[index + 1], was_redacted = _redact_param_argument(
                arguments[index + 1]
            )
            redacted = redacted or was_redacted
            index += 2
            continue
        option, separator, parameter = arguments[index].partition("=")
        if separator and option in {"--var", "--param"}:
            parameter, was_redacted = _redact_param_argument(parameter)
            arguments[index] = option + "=" + parameter
            redacted = redacted or was_redacted
        index += 1
    return shlex.join(arguments), redacted


def _redact_param_argument(argument: str) -> tuple[str, bool]:
    name, separator, _ = argument.partition("=")
    if separator and re.search(
        r"password|passwd|secret|token|api[_-]?key|access[_-]?key|auth|credential|cookie",
        name,
        re.IGNORECASE,
    ):
        return f"{name}=REPLACE_ME", True
    return argument, False


def _failure_target(action: str, config: dict[str, Any]) -> str:
    if action == "navigate":
        return str(config.get("url") or "")
    if "selector" in config:
        return str(config["selector"])
    if "label" in config:
        return f"label {config['label']}"
    if action == "screenshot":
        return str(config.get("name") or "当前页面")
    return "当前页面"


def _suggest_rerun_command(
    recipe_path: str | Path,
    out: str | Path,
    url: str | None,
    headed: bool,
    output_file: str | Path | None,
    session: str | None,
    storage_state_file: str | Path | None,
    profile: str | Path | None,
    params: dict[str, Any] | None,
) -> str:
    command = ["browser-pilot", "recipe", "replay", str(recipe_path), "--out", str(out)]
    if url is not None:
        command.extend(["--url", url])
    if session is not None:
        command.extend(["--session", session])
    if storage_state_file is not None:
        command.extend(["--storage-state", str(storage_state_file)])
    if profile is not None:
        command.extend(["--profile", str(profile)])
    for name, value in (params or {}).items():
        command.extend(["--param", f"{name}={value}"])
    if output_file is not None:
        command.extend(["--export", str(output_file)])
    if headed:
        command.append("--headed")
    return shlex.join(command)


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
    downloads: list[dict[str, Any]] | None = None,
    download_failures: list[dict[str, Any]] | None = None,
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
    if downloads or download_failures:
        lines.extend(_download_report_lines(downloads or [], download_failures or []))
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


def _download_report_lines(
    downloads: list[dict[str, Any]],
    download_failures: list[dict[str, Any]],
    *,
    chinese: bool = False,
) -> list[str]:
    status = _download_status(downloads, download_failures)
    if chinese:
        lines = ["## 下载", "", f"- 下载状态：{status}"]
        lines.extend(
            f"- 已保存 [{item['filename']}]({item['filename']})，{item['bytes']} 字节"
            for item in downloads
        )
        lines.extend(
            f"- 下载失败：{failure.get('filename') or '文件名未知'}（{failure['error']}）"
            for failure in download_failures
        )
    else:
        lines = ["## Downloads", "", f"- Status: {status}"]
        lines.extend(
            f"- Saved [{item['filename']}]({item['filename']}) ({item['bytes']} bytes)"
            for item in downloads
        )
        lines.extend(
            f"- Failed {failure.get('filename') or 'download'} ({failure['error']})"
            for failure in download_failures
        )
    lines.append("")
    return lines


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
                f"第 {index} 步需要变量 {name!r}；请通过 --var {name}=值 传入"
            )
        return str(params[name])

    return _PARAMETER.sub(replace, value)
