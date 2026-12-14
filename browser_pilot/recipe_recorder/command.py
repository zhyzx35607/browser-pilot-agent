"""Run recipes saved by :class:`RecipeStore`."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..runner import run_recipe
from .store import RecipeStore


def run_named_recipe(
    name: str,
    *,
    profile: str | Path | None = None,
    url: str | None = None,
    params: dict[str, Any] | None = None,
    out: str | Path = "results",
    headed: bool = False,
    session: str | None = None,
    storage_state_file: str | Path | None = None,
    rerun_command: str | None = None,
) -> dict[str, Any]:
    """Execute a saved recipe and return extracted values and per-step results."""
    recipe_path = RecipeStore(profile).resolve(name)
    return run_recipe(
        recipe_path,
        url=url,
        params=params,
        out=out,
        headed=headed,
        session=session,
        storage_state_file=storage_state_file,
        profile=profile,
        rerun_command=rerun_command,
    )
