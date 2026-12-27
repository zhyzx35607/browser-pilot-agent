"""Resolve user recipe paths and bundled recipe names."""

from __future__ import annotations

from pathlib import Path


_BUNDLED_RECIPE_FILES = {
    "collect-links.yaml",
    "extract-article.yaml",
    "local-form.yaml",
}


def resolve_recipe_path(path: str | Path) -> Path:
    """Prefer existing paths, then resolve supported bundled recipe targets."""
    recipe_path = Path(path).expanduser()
    if recipe_path.exists():
        return recipe_path.resolve()

    filename = recipe_path.name
    if recipe_path.parent == Path(".") and not recipe_path.suffix:
        filename += ".yaml"
    if (
        not recipe_path.is_absolute()
        and recipe_path.parent in {Path("."), Path("recipes")}
        and filename in _BUNDLED_RECIPE_FILES
    ):
        bundled_path = Path(__file__).resolve().parent.parent / "recipes" / filename
        if bundled_path.is_file():
            return bundled_path

    raise FileNotFoundError(f"找不到配方文件：{recipe_path}")
