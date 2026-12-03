"""YAML serialization for recorded Browser Pilot recipes."""

from __future__ import annotations

from typing import Any

import yaml


def serialize_recipe(name: str, steps: list[dict[str, Any]]) -> str:
    """Return an editable, stable-order YAML recipe."""
    recipe = {
        "name": name,
        "steps": steps,
    }
    return yaml.safe_dump(
        recipe,
        allow_unicode=True,
        default_flow_style=False,
        sort_keys=False,
        width=100,
    )
