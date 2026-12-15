"""Read and browse saved Browser Pilot recipe run records.

The recipe runner writes its primary record next to the other output files in
``<out>/runs/<run_id>``.  The store is used by the profile-oriented history
command, so it keeps records in ``<profile>/run_history``.  The two locations
share the same record format and this class intentionally only reads records.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

from ..browser_session import browser_profile_path


@dataclass(frozen=True)
class RunSummary:
    """A compact view of one saved recipe run."""

    run_id: str
    recipe: str
    status: str
    started_at: str
    finished_at: str
    step_count: int
    directory: Path
    record_path: Path


class RunHistoryStore:
    """Read recipe run records from a Browser Pilot profile."""

    def __init__(self, profile: str | Path | None = None) -> None:
        self.directory = browser_profile_path(profile) / "run_history"

    def list(self) -> list[RunSummary]:
        """List readable run records, newest first."""
        if not self.directory.is_dir():
            return []

        summaries: list[RunSummary] = []
        for path in self.directory.glob("*/run.json"):
            if not path.is_file():
                continue
            try:
                record = _read_record(path)
            except (OSError, ValueError, json.JSONDecodeError):
                continue
            summaries.append(_summary(path, record))

        return sorted(
            summaries,
            key=lambda item: _sort_timestamp(item.started_at),
            reverse=True,
        )

    def get(self, run_id: str) -> dict[str, Any]:
        """Load a complete run record by id."""
        path = self.resolve(run_id)
        return _read_record(path)

    def resolve(self, run_id: str) -> Path:
        """Return the JSON record path for ``run_id``.

        IDs are deliberately restricted to one path component so callers
        cannot escape the profile history directory.
        """
        normalized = _validate_run_id(run_id)
        path = self.directory / normalized / "run.json"
        history_directory = self.directory.resolve()
        try:
            resolved_path = path.resolve()
            resolved_path.relative_to(history_directory)
        except (OSError, RuntimeError, ValueError):
            raise KeyError(f"找不到运行记录：{normalized}") from None
        if not resolved_path.is_file():
            raise KeyError(f"找不到运行记录：{normalized}")
        return path

    def open(self, run_id: str) -> Path:
        """Return the most useful human-readable file for ``run_id``."""
        record_path = self.resolve(run_id)
        record = _read_record(record_path)
        run_directory = record_path.parent
        failed = _is_failed_record(record)

        candidates: list[object] = []
        if failed:
            candidates.extend(
                _record_references(
                    record,
                    (
                        "failure_report",
                        "failure_report_path",
                        "failure_report_file",
                        "failure_report_html",
                        "failure_report_md",
                        "failureReport",
                        "failureReportPath",
                        "failureReportFile",
                    ),
                )
            )
            candidates.extend(_FAILURE_REPORT_NAMES)

        candidates.extend(_record_references(record, ("report", "report_path")))
        if failed:
            candidates.extend(
                _record_references(
                    record,
                    ("failure", "error"),
                    nested_keys=(
                        "report",
                        "report_path",
                        "report_file",
                        "path",
                        "file",
                    ),
                )
            )

        artifact_references = list(
            _record_references(
                record,
                ("artifacts",),
                nested_keys=(
                    "path",
                    "file",
                    "filename",
                    "artifact",
                    "report",
                    "report_path",
                ),
            )
        )
        candidates.extend(_prioritize_artifacts(artifact_references))
        candidates.extend(("run.html", "run.md", "report.html", "report.md"))

        seen: set[str] = set()
        for reference in candidates:
            candidate = _safe_report_path(reference, run_directory)
            if candidate is None:
                continue
            key = str(candidate)
            if key in seen:
                continue
            seen.add(key)
            if candidate.is_file():
                return candidate
        return record_path


def _read_record(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"运行记录内容无效：{path}")
    return payload


def _summary(path: Path, record: dict[str, Any]) -> RunSummary:
    steps = record.get("steps")
    return RunSummary(
        run_id=str(record.get("run_id") or path.parent.name),
        recipe=str(record.get("recipe") or ""),
        status=str(record.get("status") or "unknown"),
        started_at=str(record.get("started_at") or ""),
        finished_at=str(record.get("finished_at") or ""),
        step_count=len(steps) if isinstance(steps, list) else 0,
        directory=path.parent,
        record_path=path,
    )


def _sort_timestamp(value: str) -> tuple[int, str]:
    try:
        return (1, datetime.fromisoformat(value.replace("Z", "+00:00")).isoformat())
    except ValueError:
        return (0, value)


def _validate_run_id(run_id: str) -> str:
    normalized = str(run_id).strip()
    if not normalized or normalized in {".", ".."}:
        raise ValueError("运行记录 ID 不能为空")
    if any(character in normalized for character in ("/", "\\", "\0")):
        raise ValueError("运行记录 ID 不能包含路径分隔符")
    if any(ord(character) < 32 for character in normalized):
        raise ValueError("运行记录 ID 不能包含控制字符")
    return normalized


_FAILURE_REPORT_NAMES = (
    "failure.report.md",
    "failure.report.html",
    "failure-report.md",
    "failure-report.html",
    "failure_report.md",
    "failure_report.html",
    "failure.md",
    "failure.html",
    "error.report.md",
    "error.report.html",
    "error-report.md",
    "error-report.html",
    "error.md",
    "error.html",
)


def _is_failed_record(record: dict[str, Any]) -> bool:
    return str(record.get("status") or "").strip().lower() in {
        "failed",
        "failure",
        "error",
    }


def _record_references(
    record: dict[str, Any],
    keys: tuple[str, ...],
    *,
    nested_keys: tuple[str, ...] = (),
) -> Iterator[object]:
    for key in keys:
        value = record.get(key)
        if nested_keys and isinstance(value, dict):
            for nested_key in nested_keys:
                yield from _reference_values(value.get(nested_key))
        else:
            yield from _reference_values(value)


def _reference_values(value: object) -> Iterator[object]:
    if isinstance(value, (str, Path)):
        yield value
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _reference_values(item)


def _prioritize_artifacts(references: list[object]) -> list[object]:
    report_references: list[object] = []
    other_references: list[object] = []
    for reference in references:
        suffix = Path(str(reference)).suffix.lower()
        if suffix in {".html", ".htm", ".md", ".markdown", ".txt"}:
            report_references.append(reference)
        else:
            other_references.append(reference)
    return [*report_references, *other_references]


def _safe_report_path(reference: object, run_directory: Path) -> Path | None:
    if not isinstance(reference, (str, Path)):
        return None
    value = str(reference).strip()
    if not value or "\0" in value or any(ord(char) < 32 for char in value):
        return None
    if any(part == ".." for part in re.split(r"[\\/]", value)):
        return None

    try:
        raw_path = Path(value).expanduser()
        candidate = raw_path if raw_path.is_absolute() else run_directory / raw_path
        resolved_run_directory = run_directory.resolve()
        resolved_candidate = candidate.resolve()
        resolved_candidate.relative_to(resolved_run_directory)
    except (OSError, RuntimeError, ValueError):
        return None
    return candidate


__all__ = ["RunHistoryStore", "RunSummary"]
