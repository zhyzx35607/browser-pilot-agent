"""Read and browse saved Browser Pilot recipe run records.

The recipe runner writes its primary record next to the other output files in
``<out>/runs/<run_id>``.  The store is used by the profile-oriented history
command, so it keeps records in ``<profile>/run_history``.  The two locations
share the same record format and this class intentionally only reads records.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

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
        if not path.is_file():
            raise KeyError(f"找不到运行记录：{normalized}")
        return path

    def open(self, run_id: str) -> Path:
        """Return the most useful human-readable file for ``run_id``."""
        record_path = self.resolve(run_id)
        run_directory = record_path.parent
        for filename in ("run.html", "run.md", "report.html", "report.md"):
            candidate = run_directory / filename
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


__all__ = ["RunHistoryStore", "RunSummary"]
