"""Persistent records for completed and failed recipe runs."""

from .store import RunHistoryStore, RunSummary

__all__ = ["RunHistoryStore", "RunSummary"]
