"""Build and render detailed summaries for Browser Pilot recipe runs.

The recipe runner returns a rich in-memory result while ``run.json`` stores a
small, archive-friendly record.  This module joins those two representations
without importing Playwright, so callers can use it from the CLI, tests, or a
separate reporting process.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


_MISSING = object()
_STEP_RESULT_RE = re.compile(r"^\s*(?P<number>\d+)\.\s*(?P<result>.*)$")


@dataclass
class ExtractionSummary:
    """A compact overview of one extraction and its output references."""

    name: str
    row_count: int = 0
    rows_extracted: int = 0
    rows_skipped: int = 0
    pages_visited: int = 0
    artifacts: list[str] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)
    counts: dict[str, Any] = field(default_factory=dict)

    @property
    def rows(self) -> int:
        """Alias for ``row_count`` used by callers that prefer a short name."""
        return self.row_count

    @property
    def files(self) -> list[str]:
        """Alias for output artifact references."""
        return self.artifacts

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "row_count": self.row_count,
            "rows_extracted": self.rows_extracted,
            "rows_skipped": self.rows_skipped,
            "pages_visited": self.pages_visited,
            "artifacts": list(self.artifacts),
            "stats": dict(self.stats),
            "counts": dict(self.counts),
        }

    def __getitem__(self, key: str) -> Any:
        return self.to_dict()[key]


@dataclass
class DownloadSummary:
    """A completed download and its local output location."""

    filename: str
    path: str
    bytes: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "filename": self.filename,
            "path": self.path,
            "bytes": self.bytes,
            "status": "completed",
        }

    def __getitem__(self, key: str) -> Any:
        return self.to_dict()[key]


@dataclass
class StepSummary:
    """The normalized result of one recipe step."""

    number: int
    action: str
    status: str = "unknown"
    target: str | None = None
    result: str | None = None
    error: str | None = None
    artifacts: list[str] = field(default_factory=list)
    screenshot: str | None = None

    @property
    def step(self) -> int:
        """Alias for the persisted record's ``step`` field."""
        return self.number

    @property
    def step_number(self) -> int:
        return self.number

    @property
    def files(self) -> list[str]:
        return self.artifacts

    def to_dict(self) -> dict[str, Any]:
        return {
            "step": self.number,
            "number": self.number,
            "action": self.action,
            "status": self.status,
            "target": self.target,
            "result": self.result,
            "error": self.error,
            "artifacts": list(self.artifacts),
            "screenshot": self.screenshot,
        }

    def __getitem__(self, key: str) -> Any:
        return self.to_dict()[key]


@dataclass
class FailureSummary:
    """Failure metadata and evidence references for an unsuccessful run."""

    step: int | None = None
    action: str | None = None
    target: str | None = None
    error: str | None = None
    report: str | None = None
    screenshot: str | None = None
    rerun_command: str | None = None

    @property
    def step_number(self) -> int | None:
        return self.step

    @property
    def report_path(self) -> str | None:
        return self.report

    @property
    def screenshot_path(self) -> str | None:
        return self.screenshot

    def to_dict(self) -> dict[str, Any]:
        return {
            "step": self.step,
            "action": self.action,
            "target": self.target,
            "error": self.error,
            "report": self.report,
            "screenshot": self.screenshot,
            "rerun_command": self.rerun_command,
        }

    def __getitem__(self, key: str) -> Any:
        return self.to_dict()[key]


@dataclass
class RunSummary:
    """Detailed, serializable summary of one Browser Pilot recipe run.

    Most evidence references remain exactly as supplied by the runner or
    persisted record. Archived download paths are resolved against the run
    record directory so the local file can be located from history.
    """

    run_id: str = ""
    recipe: str = ""
    status: str = "unknown"
    started_at: str = ""
    finished_at: str = ""
    page_title: str = ""
    url: str = ""
    steps: list[StepSummary] = field(default_factory=list)
    extractions: list[ExtractionSummary] = field(default_factory=list)
    downloads: list[DownloadSummary] = field(default_factory=list)
    download_failure_count: int = 0
    download_status: str = "none"
    artifacts: list[str] = field(default_factory=list)
    report: str | None = None
    screenshot: str | None = None
    failure: FailureSummary | None = None
    run_record: str | None = None
    recipe_path: str | None = None
    rerun_command: str | None = None

    @property
    def record_path(self) -> str | None:
        return self.run_record

    @property
    def extraction_stats(self) -> dict[str, dict[str, Any]]:
        return {item.name: dict(item.stats) for item in self.extractions}

    @property
    def extraction_counts(self) -> dict[str, dict[str, Any]]:
        return {item.name: dict(item.counts) for item in self.extractions}

    @property
    def artifact_references(self) -> list[str]:
        return self.artifacts

    @property
    def failure_step(self) -> int | None:
        return self.failure.step if self.failure else None

    @property
    def failure_action(self) -> str | None:
        return self.failure.action if self.failure else None

    @property
    def failure_target(self) -> str | None:
        return self.failure.target if self.failure else None

    @property
    def error(self) -> str | None:
        return self.failure.error if self.failure else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "recipe": self.recipe,
            "status": self.status,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "page_title": self.page_title,
            "url": self.url,
            "steps": [step.to_dict() for step in self.steps],
            "extractions": [item.to_dict() for item in self.extractions],
            "downloads": [item.to_dict() for item in self.downloads],
            "download_failure_count": self.download_failure_count,
            "download_status": self.download_status,
            "artifacts": list(self.artifacts),
            "report": self.report,
            "screenshot": self.screenshot,
            "failure": self.failure.to_dict() if self.failure else None,
            "run_record": self.run_record,
            "recipe_path": self.recipe_path,
            "rerun_command": self.rerun_command,
        }

    def __getitem__(self, key: str) -> Any:
        return self.to_dict()[key]

    def get(self, key: str, default: Any = None) -> Any:
        return self.to_dict().get(key, default)


def build_run_summary(
    source: Mapping[str, Any] | str | Path | RunSummary,
    *,
    runtime_result: Mapping[str, Any] | None = None,
    record_path: str | Path | None = None,
) -> RunSummary:
    """Normalize a persisted record, runtime result, or both.

    ``source`` may be a ``run.json`` path, a loaded record, or the dictionary
    returned by :func:`browser_pilot.runner.run_recipe`.  When a runtime result
    contains ``run_record``, the archived record is loaded first and runtime
    extraction data is layered on top.  Missing or legacy fields are accepted.
    """
    if isinstance(source, RunSummary):
        return source

    source_reference: str | None = None
    source_mapping: Mapping[str, Any]
    if isinstance(source, (str, Path)):
        source_reference = str(source)
        source_mapping = _read_mapping(Path(source))
    elif isinstance(source, Mapping):
        source_mapping = source
    else:
        raise TypeError("run summary source must be a mapping, JSON path, or RunSummary")

    runtime_mapping = runtime_result if isinstance(runtime_result, Mapping) else None
    if (
        runtime_mapping is None
        and source_reference is None
        and _first_reference(source_mapping, "run_record", "record_path")
        and not _looks_like_record(source_mapping)
    ):
        runtime_mapping = source_mapping
    record = dict(source_mapping)

    # A successful run result carries a run_record reference but does not carry
    # the persisted status/timestamps/step records. Prefer those when present.
    candidate_record_path = _first_reference(
        runtime_mapping or {}, "run_record", "record_path"
    ) or _first_reference(source_mapping, "run_record", "record_path")
    if candidate_record_path:
        candidate_path = Path(candidate_record_path).expanduser()
        if candidate_path.is_file() and not _looks_like_record(source_mapping):
            try:
                record = dict(_read_mapping(candidate_path))
            except (OSError, ValueError, json.JSONDecodeError):
                record = dict(source_mapping)
        if source_reference is None:
            source_reference = str(candidate_record_path)

    if runtime_mapping is not None:
        record = _merge_runtime_record(record, runtime_mapping)
    if source_reference is not None and not _first_reference(
        record, "run_record", "record_path"
    ):
        record["run_record"] = source_reference
    if record_path is not None:
        record["run_record"] = str(record_path)

    record_directory = (
        Path(record_path).expanduser().parent
        if record_path is not None
        else Path(source_reference).expanduser().parent
        if source_reference is not None
        else None
    )
    steps = _normalize_steps(record)
    extractions = _normalize_extractions(record, steps)
    downloads, download_failure_count, download_status = _normalize_downloads(
        record, record_directory
    )
    artifacts = _references(record.get("artifacts"))

    failure = _normalize_failure(record, steps, artifacts)
    status = _text(_first_value(record, "status"), "unknown")
    if failure is not None and status == "unknown":
        status = "failed"

    return RunSummary(
        run_id=_text(_first_value(record, "run_id", "id")),
        recipe=_text(_first_value(record, "recipe", "recipe_name", "name")),
        status=status,
        started_at=_text(_first_value(record, "started_at", "started", "start_time")),
        finished_at=_text(
            _first_value(record, "finished_at", "finished", "finish_time", "ended_at")
        ),
        page_title=_text(_first_value(record, "page_title", "title")),
        url=_text(_first_value(record, "url", "page_url")),
        steps=steps,
        extractions=extractions,
        downloads=downloads,
        download_failure_count=download_failure_count,
        download_status=download_status,
        artifacts=artifacts,
        report=_reference_or_none(_first_value(record, "report", "report_path")),
        screenshot=_reference_or_none(
            _first_value(record, "screenshot", "screenshot_path")
        ),
        failure=failure,
        run_record=_reference_or_none(
            _first_value(record, "run_record", "record_path")
        ),
        recipe_path=_reference_or_none(
            _first_value(record, "recipe_path", "recipe_file")
        ),
        rerun_command=_reference_or_none(
            _first_value(record, "rerun_command", "rerun")
        ),
    )


def render_run_summary(
    summary_or_source: RunSummary | Mapping[str, Any] | str | Path,
    format: str = "markdown",
    *,
    output_format: str | None = None,
) -> str:
    """Render a summary as Markdown or JSON text."""
    summary = (
        summary_or_source
        if isinstance(summary_or_source, RunSummary)
        else build_run_summary(summary_or_source)
    )
    selected_format = (output_format or format or "markdown").casefold()
    if selected_format in {"md", "markdown", ".md"}:
        return _render_markdown(summary)
    if selected_format in {"json", ".json"}:
        return json.dumps(summary.to_dict(), ensure_ascii=False, indent=2) + "\n"
    raise ValueError("summary format must be 'markdown' or 'json'")


def write_run_summary(
    summary_or_source: RunSummary | Mapping[str, Any] | str | Path,
    output: str | Path,
    format: str | None = None,
    *,
    output_format: str | None = None,
) -> Path:
    """Render and write a summary, returning the unchanged output path."""
    output_path = Path(output).expanduser()
    selected_format = output_format or format
    if selected_format is None:
        selected_format = "json" if output_path.suffix.casefold() == ".json" else "markdown"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        render_run_summary(
            summary_or_source, selected_format, output_format=selected_format
        ),
        encoding="utf-8",
    )
    return output_path


def _read_mapping(path: Path) -> Mapping[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, Mapping):
        raise ValueError(f"run record must contain a JSON object: {path}")
    return payload


def _looks_like_record(value: Mapping[str, Any]) -> bool:
    if any(key in value for key in ("status", "started_at", "finished_at")):
        return True
    steps = value.get("steps")
    return isinstance(steps, list) and bool(steps) and all(
        isinstance(item, Mapping) for item in steps
    )


def _merge_runtime_record(
    record: dict[str, Any], runtime: Mapping[str, Any]
) -> dict[str, Any]:
    merged = dict(record)
    for key, value in runtime.items():
        if value is None:
            continue
        # ``run_recipe`` uses ``steps`` for human-readable strings, whereas
        # run.json uses it for detailed step mappings. Keep the latter.
        if key == "steps" and isinstance(value, list):
            if value and all(isinstance(item, Mapping) for item in value):
                merged[key] = value
            elif "steps" not in merged or not isinstance(merged.get("steps"), list):
                merged[key] = value
            continue
        merged[key] = value
    return merged


def _normalize_steps(record: Mapping[str, Any]) -> list[StepSummary]:
    raw_steps = record.get("steps")
    if not isinstance(raw_steps, list):
        raw_steps = []
    detailed: list[StepSummary] = []
    for index, raw_step in enumerate(raw_steps, start=1):
        detailed.append(_normalize_step(raw_step, index))

    # A runtime result may only expose ``step_results``. Fill absent details
    # while retaining persisted status, target, and evidence when available.
    raw_results = record.get("step_results")
    if isinstance(raw_results, list):
        results_by_number: dict[int, Mapping[str, Any]] = {}
        for index, item in enumerate(raw_results, start=1):
            if isinstance(item, Mapping):
                number = _integer(_first_value(item, "step", "number", "index"), index)
                results_by_number[number] = item
        for index, item in enumerate(detailed, start=1):
            result = results_by_number.get(item.number or index)
            if result is not None:
                if item.action in {"", "unknown"}:
                    item.action = _text(result.get("action"), item.action)
                if not item.result:
                    item.result = _reference_or_none(result.get("result"))
        if not detailed:
            detailed = [_normalize_step(item, index) for index, item in enumerate(raw_results, 1)]

    return detailed


def _normalize_step(value: Any, default_number: int) -> StepSummary:
    if isinstance(value, Mapping):
        number = _integer(_first_value(value, "step", "number", "index"), default_number)
        artifacts = _references(value.get("artifacts"))
        screenshot = _reference_or_none(value.get("screenshot"))
        if screenshot and screenshot not in artifacts:
            artifacts.append(screenshot)
        return StepSummary(
            number=number,
            action=_text(_first_value(value, "action", "type"), "unknown"),
            status=_text(_first_value(value, "status", "state"), "unknown"),
            target=_reference_or_none(_first_value(value, "target", "selector")),
            result=_reference_or_none(_first_value(value, "result", "detail", "message")),
            error=_reference_or_none(value.get("error")),
            artifacts=artifacts,
            screenshot=screenshot,
        )
    if isinstance(value, str):
        match = _STEP_RESULT_RE.match(value)
        result = match.group("result") if match else value
        number = int(match.group("number")) if match else default_number
        return StepSummary(number=number, action="unknown", status="success", result=result)
    return StepSummary(number=default_number, action="unknown")


def _normalize_extractions(
    record: Mapping[str, Any], steps: list[StepSummary]
) -> list[ExtractionSummary]:
    default_name = _text(_first_value(record, "extraction_name", "extract_name"), "extraction")
    extracted_map = _named_extractions(
        _first_value(record, "extracted", "extraction_results", "extraction_data"),
        default_name,
        _ROW_DATA_KEYS + _EXTRACTION_COUNT_KEYS,
    )
    stats_map = _named_extractions(
        _first_value(record, "extraction_stats", "extract_stats", "extraction_metrics"),
        default_name,
        _EXTRACTION_STAT_KEYS,
    )
    counts_map = _named_extractions(
        _first_value(record, "extraction_counts", "extract_counts", "row_counts"),
        default_name,
        _EXTRACTION_COUNT_KEYS,
    )
    explicit_artifacts = _first_value(
        record, "extraction_artifacts", "extraction_files", "extraction_outputs"
    )
    artifact_map = _named_extractions(explicit_artifacts, default_name, ())

    # Accept summaries emitted by this module as well as older records that
    # stored one extraction directly under ``extractions``.
    raw_extractions = record.get("extractions")
    if isinstance(raw_extractions, Mapping):
        legacy_map = _named_extractions(raw_extractions, default_name, _ROW_DATA_KEYS)
        for name, value in legacy_map.items():
            extracted_map.setdefault(name, value)
    elif isinstance(raw_extractions, Sequence) and not isinstance(
        raw_extractions, (str, bytes, bytearray)
    ):
        for index, value in enumerate(raw_extractions, start=1):
            if not isinstance(value, Mapping):
                extracted_map.setdefault(f"extraction-{index}", value)
                continue
            name = _text(_first_value(value, "name", "key", "id"), f"extraction-{index}")
            row_data = _first_value(value, *_ROW_DATA_KEYS, "value")
            if row_data is not None:
                extracted_map.setdefault(name, row_data)
            elif any(key in value for key in _EXTRACTION_COUNT_KEYS):
                extracted_map.setdefault(name, value)
            item_stats = value.get("stats")
            if isinstance(item_stats, Mapping):
                stats_map.setdefault(name, item_stats)
            elif any(key in value for key in _EXTRACTION_STAT_KEYS):
                stats_map.setdefault(name, value)
            item_counts = value.get("counts")
            if item_counts is not None:
                counts_map.setdefault(name, item_counts)
            elif any(key in value for key in _EXTRACTION_COUNT_KEYS):
                counts_map.setdefault(name, value)
            item_artifacts = _first_value(value, "artifacts", "files", "outputs")
            if item_artifacts is not None:
                artifact_map.setdefault(name, item_artifacts)

    for name, value in list(extracted_map.items()):
        if isinstance(value, Mapping):
            nested_stats = value.get("stats")
            if isinstance(nested_stats, Mapping):
                stats_map.setdefault(name, nested_stats)
            nested_counts = value.get("counts")
            if nested_counts is not None:
                counts_map.setdefault(name, nested_counts)
            nested_artifacts = _first_value(value, "artifacts", "files", "outputs")
            if nested_artifacts is not None:
                artifact_map.setdefault(name, nested_artifacts)

    names: list[str] = []
    for mapping in (extracted_map, stats_map, counts_map, artifact_map):
        for name in mapping:
            if str(name) not in names:
                names.append(str(name))
    extraction_steps = [step for step in steps if step.action in {"extract", "extract-table"}]
    for step in extraction_steps:
        inferred_name = _infer_extraction_name(step)
        if inferred_name and inferred_name not in names:
            names.append(inferred_name)
    if not names and extraction_steps:
        names.extend(f"extract-{step.number}" for step in extraction_steps)

    output: list[ExtractionSummary] = []
    for position, name in enumerate(names):
        raw_rows = extracted_map.get(name, _MISSING)
        rows = _row_count(raw_rows)
        raw_stats = stats_map.get(name)
        stat_values = _metric_values(raw_stats, _EXTRACTION_STAT_KEYS)
        raw_counts = counts_map.get(name)
        count_values = _metric_values(raw_counts, _EXTRACTION_COUNT_KEYS)
        rows_extracted = _integer(
            _first_value(
                stat_values,
                "rows_extracted",
                "extracted",
                "row_count",
                "rows",
                "count",
                "total_rows",
                "total",
            ),
            _integer(
                _first_value(
                    count_values,
                    "rows_extracted",
                    "extracted",
                    "row_count",
                    "rows",
                    "count",
                    "total_rows",
                    "total",
                ),
                _integer(rows, 0),
            ),
        )
        row_count = rows if rows is not None else rows_extracted
        row_count = _integer(row_count)
        row_count = max(row_count, 0)
        rows_skipped = _integer(
            _first_value(stat_values, "rows_skipped", "skipped", "skipped_rows"),
            _integer(
                _first_value(count_values, "rows_skipped", "skipped", "skipped_rows"), 0
            ),
        )
        pages_visited = _integer(
            _first_value(stat_values, "pages_visited", "pages", "page_count"),
            _integer(_first_value(count_values, "pages_visited", "pages", "page_count"), 0),
        )
        item_artifacts = _references(artifact_map.get(name))
        if position < len(extraction_steps):
            for reference in extraction_steps[position].artifacts:
                if reference not in item_artifacts:
                    item_artifacts.append(reference)
        if not item_artifacts:
            item_artifacts = _artifacts_for_name(name, record.get("artifacts"))
        output.append(
            ExtractionSummary(
                name=name,
                row_count=row_count,
                rows_extracted=max(rows_extracted, 0),
                rows_skipped=max(rows_skipped, 0),
                pages_visited=max(pages_visited, 0),
                artifacts=item_artifacts,
                stats=stat_values,
                counts=count_values,
            )
        )
    return output


def _normalize_downloads(
    record: Mapping[str, Any], record_directory: Path | None
) -> tuple[list[DownloadSummary], int, str]:
    raw_downloads = record.get("downloads")
    if isinstance(raw_downloads, Sequence) and not isinstance(
        raw_downloads, (str, bytes, bytearray)
    ):
        download_items = raw_downloads
    else:
        download_items = []

    downloads: list[DownloadSummary] = []
    for item in download_items:
        if not isinstance(item, Mapping):
            continue
        item_status = _text(item.get("status")).casefold()
        if item_status in {"failed", "failure", "error", "aborted"}:
            continue
        raw_path = _first_value(item, "path", "saved_path", "file")
        if not isinstance(raw_path, (str, Path)) or not str(raw_path).strip():
            continue
        path = Path(raw_path).expanduser()
        if not path.is_absolute():
            path = (record_directory / path) if record_directory is not None else path
        absolute_path = path.resolve()
        filename = _text(_first_value(item, "filename", "name")) or absolute_path.name
        downloads.append(
            DownloadSummary(
                filename=filename,
                path=str(absolute_path),
                bytes=max(_integer(_first_value(item, "bytes", "size_bytes"), 0), 0),
            )
        )

    raw_failures = record.get("download_failures")
    if isinstance(raw_failures, Sequence) and not isinstance(
        raw_failures, (str, bytes, bytearray)
    ):
        listed_failure_count = len(raw_failures)
    elif raw_failures is None:
        listed_failure_count = 0
    else:
        listed_failure_count = 1
    explicit_status = _text(record.get("download_status")).casefold()
    failure_count = max(
        listed_failure_count,
        _integer(record.get("download_failure_count"), 0),
        0,
    )
    if failure_count == 0 and explicit_status in {"partial", "failed"}:
        failure_count = 1

    derived_status = "none"
    if downloads and failure_count:
        derived_status = "partial"
    elif downloads:
        derived_status = "completed"
    elif failure_count:
        derived_status = "failed"

    known_statuses = {"none", "completed", "partial", "failed"}
    status = (
        derived_status
        if derived_status != "none"
        else explicit_status
        if explicit_status in known_statuses
        else "none"
    )
    return downloads, failure_count, status


def _normalize_failure(
    record: Mapping[str, Any], steps: list[StepSummary], artifacts: list[str]
) -> FailureSummary | None:
    status = _text(record.get("status"), "unknown").casefold()
    raw_failure = record.get("failure")
    failure_map = raw_failure if isinstance(raw_failure, Mapping) else {}
    failed_step = next((step for step in steps if step.status.casefold() in {"failed", "failure", "error"}), None)
    failure_step = _integer(
        _first_value(record, "failure_step"),
        _integer(_first_value(failure_map, "step", "step_number"), failed_step.number if failed_step else 0),
    )
    if failure_step <= 0:
        failure_step = None
    failure_action = _text(
        _first_value(record, "failure_action"),
        _text(_first_value(failure_map, "action"), failed_step.action if failed_step else ""),
    ) or None
    failure_target = _reference_or_none(
        _first_value(record, "failure_target")
    ) or _reference_or_none(_first_value(failure_map, "target"))
    if failure_target is None and failed_step:
        failure_target = failed_step.target
    error = _reference_or_none(_first_value(record, "error")) or _reference_or_none(
        _first_value(failure_map, "error")
    )
    if error is None and failed_step:
        error = failed_step.error

    report = _reference_or_none(
        _first_value(
            record,
            "failure_report",
            "failure_report_path",
            "failure_report_file",
        )
    ) or _reference_or_none(_first_value(failure_map, "report", "report_path", "file"))
    screenshot = _reference_or_none(
        _first_value(
            record,
            "failure_screenshot",
            "failure_screenshot_path",
            "failure_screenshot_file",
        )
    ) or _reference_or_none(_first_value(failure_map, "screenshot", "screenshot_path"))
    if failed_step:
        report = report or _first_suffix(failed_step.artifacts, (".md", ".markdown", ".html"))
        screenshot = screenshot or failed_step.screenshot or _first_suffix(
            failed_step.artifacts, (".png", ".jpg", ".jpeg", ".webp")
        )
    report = report or _first_suffix(artifacts, ("failure.report.md", "failure.md", ".report.md"))
    screenshot = screenshot or _first_suffix(artifacts, ("failure.png", ".png"))
    rerun = _reference_or_none(_first_value(record, "rerun_command", "rerun"))
    rerun = rerun or _reference_or_none(_first_value(failure_map, "rerun_command", "rerun"))

    if status not in {"failed", "failure", "error"} and not any(
        value is not None for value in (failure_step, error, report, screenshot)
    ):
        return None
    return FailureSummary(
        step=failure_step,
        action=failure_action,
        target=failure_target,
        error=error,
        report=report,
        screenshot=screenshot,
        rerun_command=rerun,
    )


def _infer_extraction_name(step: StepSummary) -> str | None:
    if not step.target:
        return None
    # Legacy records occasionally store the extraction name as the target.
    if step.action in {"extract", "extract-table"} and not re.search(
        r"[.#\[\]:>+~,*]", step.target
    ):
        return step.target
    return None


_ROW_DATA_KEYS = ("rows", "data", "items", "results", "records")
_EXTRACTION_STAT_KEYS = (
    "rows_extracted",
    "extracted",
    "row_count",
    "rows",
    "rows_skipped",
    "skipped",
    "skipped_rows",
    "pages_visited",
    "pages",
    "page_count",
    "rows_seen",
)
_EXTRACTION_COUNT_KEYS = (
    "rows_extracted",
    "extracted",
    "row_count",
    "rows",
    "count",
    "total_rows",
    "total",
    "rows_skipped",
    "skipped",
    "skipped_rows",
    "pages_visited",
    "pages",
    "page_count",
)


def _named_extractions(
    value: Any, default_name: str, direct_value_keys: Sequence[str]
) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, Mapping):
        if any(key in value for key in direct_value_keys):
            return {default_name: value}
        return {str(name): item for name, item in value.items()}
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return {default_name: value}
    return {default_name: value}


def _metric_values(value: Any, metric_keys: Sequence[str]) -> dict[str, Any]:
    if isinstance(value, Mapping):
        if any(key in value for key in metric_keys):
            return {key: value[key] for key in metric_keys if key in value}
        return {}
    if value is None or value is _MISSING:
        return {}
    return {"rows_extracted": value}


def _artifacts_for_name(name: str, raw: Any) -> list[str]:
    references = _references(raw)
    if not references:
        return []
    safe_name = re.sub(r"[^\w.-]+", "-", name, flags=re.UNICODE).strip("-").casefold()
    selected = []
    for reference in references:
        stem = Path(reference).stem.casefold()
        if stem == safe_name or stem.startswith(f"{safe_name}-"):
            selected.append(reference)
    return selected


def _row_count(value: Any) -> int | None:
    if value is _MISSING or value is None:
        return None
    if isinstance(value, Mapping):
        for key in _ROW_DATA_KEYS:
            if key in value:
                count = _row_count(value[key])
                if count is not None:
                    return count
        for key in _EXTRACTION_COUNT_KEYS:
            if key in value:
                count = _count_value(value[key])
                if count is not None:
                    return count
        return None
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return len(value)
    return _count_value(value)


def _count_value(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            return None
    return None


def _first_value(mapping: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in mapping and mapping[key] is not None:
            return mapping[key]
    return None


def _first_reference(mapping: Mapping[str, Any], *keys: str) -> str | None:
    return _reference_or_none(_first_value(mapping, *keys))


def _reference_or_none(value: Any) -> str | None:
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, str):
        return value
    return None


def _references(value: Any) -> list[str]:
    if isinstance(value, (str, Path)):
        return [str(value)]
    if isinstance(value, Mapping):
        for key in ("path", "file", "filename", "artifact", "report", "report_path"):
            if key in value:
                return _references(value[key])
        return []
    if isinstance(value, Iterable) and not isinstance(value, (bytes, bytearray)):
        output: list[str] = []
        for item in value:
            for reference in _references(item):
                if reference not in output:
                    output.append(reference)
        return output
    return []


def _first_suffix(references: Iterable[str], suffixes: Iterable[str]) -> str | None:
    normalized = tuple(suffix.casefold() for suffix in suffixes)
    for reference in references:
        value = reference.casefold()
        if any(value.endswith(suffix) for suffix in normalized):
            return reference
    return None


def _integer(value: Any, default: int = 0) -> int:
    if isinstance(value, bool):
        return int(value)
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _text(value: Any, default: str = "") -> str:
    if value is None:
        return default
    return str(value)


def _md(value: Any) -> str:
    return str(value or "").replace("`", "\\`").replace("|", "\\|").replace("\n", " ").strip()


def _render_markdown(summary: RunSummary) -> str:
    lines = [
        "# Browser Pilot Run Summary",
        "",
        f"- Run ID: `{_md(summary.run_id)}`",
        f"- Recipe: `{_md(summary.recipe)}`",
        f"- Status: **{_md(summary.status)}**",
    ]
    if summary.started_at:
        lines.append(f"- Started: {_md(summary.started_at)}")
    if summary.finished_at:
        lines.append(f"- Finished: {_md(summary.finished_at)}")
    if summary.run_record:
        lines.append(f"- Run record: `{_md(summary.run_record)}`")
    if summary.recipe_path:
        lines.append(f"- Recipe path: `{_md(summary.recipe_path)}`")

    lines.extend(["", "## Page", ""])
    lines.append(f"- Title: {_md(summary.page_title) or '（none）'}")
    lines.append(f"- URL: `{_md(summary.url)}`" if summary.url else "- URL: （none）")

    lines.extend(["", "## Extractions", ""])
    if summary.extractions:
        lines.extend(
            [
                "| Name | Rows | Skipped | Pages | Artifacts |",
                "| --- | ---: | ---: | ---: | --- |",
            ]
        )
        for extraction in summary.extractions:
            refs = ", ".join(f"`{_md(item)}`" for item in extraction.artifacts) or "—"
            lines.append(
                f"| `{_md(extraction.name)}` | {extraction.rows_extracted or extraction.row_count} | "
                f"{extraction.rows_skipped} | {extraction.pages_visited} | {refs} |"
            )
    else:
        lines.append("No extraction outputs.")

    lines.extend(["", "## Downloads", ""])
    lines.append(f"- Status: {_md(summary.download_status)}")
    if summary.downloads:
        for download in summary.downloads:
            lines.append(
                f"- `{_md(download.filename)}` ({download.bytes} bytes): "
                f"`{_md(download.path)}`"
            )
    else:
        lines.append("No completed downloads.")
    if summary.download_failure_count:
        lines.append(f"- Failed downloads: {summary.download_failure_count}")

    lines.extend(["", "## Steps", ""])
    if summary.steps:
        for step in summary.steps:
            label = f"{step.number}. `{_md(step.action)}` — {_md(step.status)}"
            lines.append(f"### {label}")
            if step.target:
                lines.append(f"- Target: `{_md(step.target)}`")
            if step.result:
                lines.append(f"- Result: {_md(step.result)}")
            if step.error:
                lines.append(f"- Error: {_md(step.error)}")
            if step.artifacts:
                lines.append(f"- Artifacts: {', '.join(f'`{_md(item)}`' for item in step.artifacts)}")
            lines.append("")
    else:
        lines.append("No step records.")

    if summary.failure:
        failure = summary.failure
        lines.extend(["", "## Failure", ""])
        if failure.step is not None:
            lines.append(f"- Step: {failure.step}")
        if failure.action:
            lines.append(f"- Action: `{_md(failure.action)}`")
        if failure.target:
            lines.append(f"- Target: `{_md(failure.target)}`")
        if failure.error:
            lines.append(f"- Error: {_md(failure.error)}")
        if failure.report:
            lines.append(f"- Failure report: `{_md(failure.report)}`")
        if failure.screenshot:
            lines.append(f"- Failure screenshot: `{_md(failure.screenshot)}`")
        if failure.rerun_command:
            lines.append(f"- Rerun command: `{_md(failure.rerun_command)}`")

    lines.extend(["", "## Run Artifacts", ""])
    if summary.report:
        lines.append(f"- Report: `{_md(summary.report)}`")
    if summary.screenshot:
        lines.append(f"- Screenshot: `{_md(summary.screenshot)}`")
    for artifact in summary.artifacts:
        lines.append(f"- `{_md(artifact)}`")
    if not summary.report and not summary.screenshot and not summary.artifacts:
        lines.append("No run-level artifacts.")

    return "\n".join(lines).rstrip() + "\n"


# Friendly aliases for integrations that prefer verb-oriented names.
summarize_run = build_run_summary
format_run_summary = render_run_summary


__all__ = [
    "DownloadSummary",
    "ExtractionSummary",
    "FailureSummary",
    "RunSummary",
    "StepSummary",
    "build_run_summary",
    "format_run_summary",
    "render_run_summary",
    "summarize_run",
    "write_run_summary",
]
