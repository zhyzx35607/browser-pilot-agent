"""Store named browser recipes alongside a Browser Pilot profile."""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, unquote
from typing import Any

import yaml

from ..browser_session import browser_profile_path


@dataclass(frozen=True)
class RecipeSummary:
    """A saved recipe's name, path, edit time, and step count."""

    name: str
    updated_at: datetime
    path: Path
    step_count: int


class RecipeStore:
    """Manage editable YAML recipes inside the selected browser profile."""

    def __init__(self, profile: str | Path | None = None) -> None:
        self.directory = browser_profile_path(profile) / "recipes"

    def save(
        self, name: str, recipe: dict[str, Any] | list[dict[str, Any]]
    ) -> RecipeSummary:
        """Create or replace a named recipe, writing atomically with private mode."""
        normalized_name = _validate_name(name)
        if isinstance(recipe, list):
            recipe = {"name": normalized_name, "steps": recipe}
        if not isinstance(recipe, dict):
            raise ValueError("任务配方必须是 YAML 映射或步骤列表")
        steps = recipe.get("steps")
        if not isinstance(steps, list) or not steps:
            raise ValueError("任务配方必须包含非空 steps 步骤列表")
        payload = dict(recipe)
        payload["name"] = normalized_name
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self._path(normalized_name)
        temporary_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.directory,
                prefix=".recipe-",
                suffix=".tmp",
                delete=False,
            ) as temporary_file:
                temporary_path = Path(temporary_file.name)
                yaml.safe_dump(
                    payload,
                    temporary_file,
                    allow_unicode=True,
                    default_flow_style=False,
                    sort_keys=False,
                    width=100,
                )
            temporary_path.chmod(0o600)
            temporary_path.replace(path)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
        return self._summary(normalized_name, path, len(steps))

    def get(self, name: str) -> dict[str, Any]:
        """Load a recipe's YAML document by name."""
        path = self.resolve(name)
        try:
            recipe = yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError as exc:
            raise ValueError(f"任务配方 YAML 格式错误：{name}: {exc}") from exc
        if not isinstance(recipe, dict) or not isinstance(recipe.get("steps"), list):
            raise ValueError(f"任务配方内容无效：{name}")
        return recipe

    def list(self) -> list[RecipeSummary]:
        """List saved recipes in name order."""
        if not self.directory.is_dir():
            return []
        summaries: list[RecipeSummary] = []
        for path in self.directory.glob("*.yaml"):
            if not path.is_file():
                continue
            name = unquote(path.stem)
            try:
                recipe = yaml.safe_load(path.read_text(encoding="utf-8"))
                steps = recipe.get("steps", []) if isinstance(recipe, dict) else []
                count = len(steps) if isinstance(steps, list) else 0
            except (OSError, yaml.YAMLError):
                count = 0
            summaries.append(self._summary(name, path, count))
        return sorted(summaries, key=lambda item: item.name.casefold())

    def delete(self, name: str) -> RecipeSummary:
        """Delete and return a saved recipe."""
        normalized_name = _validate_name(name)
        path = self._path(normalized_name)
        if not path.is_file():
            raise KeyError(f"找不到任务配方：{normalized_name}")
        try:
            recipe = self.get(normalized_name)
            step_count = len(recipe.get("steps", []))
        except (OSError, ValueError):
            # A damaged recipe should still be removable from the manager.
            step_count = 0
        summary = self._summary(normalized_name, path, step_count)
        path.unlink()
        return summary

    def resolve(self, name: str) -> Path:
        """Return a saved YAML recipe path."""
        normalized_name = _validate_name(name)
        path = self._path(normalized_name)
        if not path.is_file():
            raise KeyError(f"找不到任务配方：{normalized_name}")
        return path

    def path_for(self, name: str) -> Path:
        """Return the YAML path where a recipe with ``name`` should be recorded."""
        normalized_name = _validate_name(name)
        self.directory.mkdir(parents=True, exist_ok=True)
        return self._path(normalized_name)

    def _path(self, name: str) -> Path:
        return self.directory / f"{quote(name, safe='')}.yaml"

    @staticmethod
    def _summary(name: str, path: Path, step_count: int) -> RecipeSummary:
        return RecipeSummary(
            name=name,
            updated_at=datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc),
            path=path,
            step_count=step_count,
        )


def _validate_name(name: str) -> str:
    normalized_name = name.strip()
    if not normalized_name:
        raise ValueError("任务配方名称不能为空")
    if normalized_name in {".", ".."} or any(
        character in normalized_name for character in ("/", "\\", "\0")
    ):
        raise ValueError("任务配方名称不能包含路径分隔符")
    if any(ord(character) < 32 for character in normalized_name):
        raise ValueError("任务配方名称不能包含控制字符")
    return normalized_name
