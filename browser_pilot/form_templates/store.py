"""Persist reusable form templates alongside the selected browser profile."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote

from ..browser_session import browser_profile_path


class FormTemplateStore:
    """Manage named form templates in a browser profile."""

    def __init__(self, profile: str | Path | None = None) -> None:
        self.directory = browser_profile_path(profile) / "form-templates"

    def list(self) -> list[str]:
        """List saved template names in case-insensitive order."""
        names = [
            unquote(path.stem)
            for path in self.directory.glob("*.json")
            if not path.is_symlink() and path.is_file()
        ]
        return sorted(names, key=str.casefold)

    def get(self, name: str) -> dict[str, Any]:
        """Load a saved template by name."""
        path = self._resolve(name)
        stored_name = unquote(path.stem)
        try:
            template = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ValueError(f"填表模板 JSON 格式错误：{stored_name}") from exc
        if not isinstance(template, dict) or template.get("name") != stored_name:
            raise ValueError(f"填表模板内容无效：{stored_name}")
        return _template(stored_name, template.get("url"), template.get("fields"))

    def create(
        self, name: str, url: str, fields: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Create a template without replacing an existing one."""
        name = _validate_name(name)
        template = _template(name, url, fields)
        if any(saved.casefold() == name.casefold() for saved in self.list()):
            raise ValueError(f"填表模板名称已存在：{name}")
        self._write(template, replace=False)
        return template

    def copy(self, source: str, name: str) -> dict[str, Any]:
        """Copy a template under a new name, retaining field values and metadata."""
        original = self.get(source)
        return self.create(name, original["url"], original["fields"])

    def edit(
        self, name: str, fields: list[dict[str, Any]], *, url: str | None = None
    ) -> dict[str, Any]:
        """Save changes, retaining the current URL unless explicitly changed."""
        saved = self.get(name)
        template = _template(saved["name"], saved["url"] if url is None else url, fields)
        self._write(template, replace=True)
        return template

    def delete(self, name: str) -> str:
        """Delete a template and return its saved name."""
        path = self._resolve(name)
        path.unlink()
        return unquote(path.stem)

    def _resolve(self, name: str) -> Path:
        name = _validate_name(name)
        for saved in self.list():
            if saved.casefold() == name.casefold():
                return self._path(saved)
        raise KeyError(f"找不到填表模板：{name}")

    def _path(self, name: str) -> Path:
        return self.directory / f"{quote(name, safe='')}.json"

    def _write(self, template: dict[str, Any], *, replace: bool) -> None:
        name = template["name"]
        path = self._path(name)
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        temporary_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.directory,
                prefix=".form-template-",
                suffix=".tmp",
                delete=False,
            ) as temporary_file:
                temporary_path = Path(temporary_file.name)
                json.dump(template, temporary_file, ensure_ascii=False, indent=2)
                temporary_file.write("\n")
            temporary_path.chmod(0o600)
            if replace:
                temporary_path.replace(path)
            else:
                try:
                    path.hardlink_to(temporary_path)
                except FileExistsError as exc:
                    raise ValueError(f"填表模板名称已存在：{name}") from exc
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)


def _validate_name(name: str) -> str:
    if not isinstance(name, str):
        raise ValueError("填表模板名称必须是文本")
    normalized_name = name.strip()
    if not normalized_name:
        raise ValueError("填表模板名称不能为空")
    if normalized_name in {".", ".."} or any(
        character in normalized_name for character in ("/", "\\", "\0")
    ):
        raise ValueError("填表模板名称不能包含路径分隔符")
    if any(ord(character) < 32 for character in normalized_name):
        raise ValueError("填表模板名称不能包含控制字符")
    return normalized_name


def _template(name: str, url: Any, fields: Any) -> dict[str, Any]:
    if not isinstance(url, str) or not url.strip():
        raise ValueError("填表模板网页地址不能为空")
    if not isinstance(fields, list) or not fields:
        raise ValueError("填表模板必须包含非空字段列表")
    for index, field in enumerate(fields, start=1):
        if not isinstance(field, dict):
            raise ValueError(f"第 {index} 个模板字段必须是对象")
        for key in ("label", "selector", "type", "name"):
            if not isinstance(field.get(key), str):
                raise ValueError(f"第 {index} 个模板字段缺少有效的 {key}")
        value = field.get("value")
        if not isinstance(value, (str, bool)) and not (
            isinstance(value, list) and all(isinstance(item, str) for item in value)
        ):
            raise ValueError(f"第 {index} 个模板字段的值必须是文本、布尔值或文本列表")
    return {"name": name, "url": url.strip(), "fields": fields}
