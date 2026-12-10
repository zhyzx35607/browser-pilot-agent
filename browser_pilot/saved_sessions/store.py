"""Save named Playwright storage states inside the selected browser profile."""

from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, unquote

from ..browser_session import browser_profile_path


@dataclass(frozen=True)
class SavedSession:
    """A named browser state and the time its storage state was last saved."""

    name: str
    updated_at: datetime
    path: Path


class SessionStore:
    """Manage storage-state JSON files under a browser profile."""

    def __init__(self, profile: str | Path | None = None) -> None:
        self.directory = browser_profile_path(profile) / "saved_sessions"

    def save(self, name: str, storage_state: dict[str, object]) -> SavedSession:
        """Save a Playwright storage-state object under a name."""
        normalized_name = _validate_name(name)
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self._path(normalized_name)
        temporary_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.directory,
                prefix=".session-",
                suffix=".tmp",
                delete=False,
            ) as temporary_file:
                temporary_path = Path(temporary_file.name)
                json.dump(storage_state, temporary_file, ensure_ascii=False, indent=2)
                temporary_file.write("\n")
            temporary_path.chmod(0o600)
            temporary_path.replace(path)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
        return self._session(normalized_name, path)

    def list(self) -> list[SavedSession]:
        """List available states ordered by name."""
        if not self.directory.is_dir():
            return []
        sessions = [
            self._session(unquote(path.stem), path)
            for path in self.directory.glob("*.json")
            if path.is_file()
        ]
        return sorted(sessions, key=lambda session: session.name.casefold())

    def resolve(self, name: str) -> Path:
        """Return the Playwright-compatible storage-state file for ``name``."""
        normalized_name = _validate_name(name)
        path = self._path(normalized_name)
        if not path.is_file():
            raise KeyError(f"找不到已保存的会话：{normalized_name}")
        return path

    def delete(self, name: str) -> SavedSession:
        """Delete and return a named storage state."""
        path = self.resolve(name)
        session = self._session(_validate_name(name), path)
        path.unlink()
        return session

    def _path(self, name: str) -> Path:
        return self.directory / f"{quote(name, safe='')}.json"

    @staticmethod
    def _session(name: str, path: Path) -> SavedSession:
        updated_at = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
        return SavedSession(name=name, updated_at=updated_at, path=path)


def save_session(
    name: str,
    storage_state: dict[str, object],
    *,
    profile: str | Path | None = None,
) -> SavedSession:
    return SessionStore(profile).save(name, storage_state)


def list_sessions(*, profile: str | Path | None = None) -> list[SavedSession]:
    return SessionStore(profile).list()


def resolve_session(name: str, *, profile: str | Path | None = None) -> Path:
    return SessionStore(profile).resolve(name)


def get_session_path(name: str, *, profile: str | Path | None = None) -> Path:
    return resolve_session(name, profile=profile)


def delete_session(
    name: str, *, profile: str | Path | None = None
) -> SavedSession:
    return SessionStore(profile).delete(name)


def _validate_name(name: str) -> str:
    normalized_name = name.strip()
    if not normalized_name:
        raise ValueError("会话名称不能为空")
    if normalized_name in {".", ".."} or any(
        character in normalized_name for character in ("/", "\\", "\0")
    ):
        raise ValueError("会话名称不能包含路径分隔符")
    if any(ord(character) < 32 for character in normalized_name):
        raise ValueError("会话名称不能包含控制字符")
    return normalized_name
