"""Write Playwright storage state to a user-selected JSON file."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit


def save_storage_state(
    storage_state: dict[str, Any], path: str | Path
) -> tuple[Path, list[str]]:
    """Atomically save a Playwright state file and return its website domains."""
    target = Path(path).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=target.parent,
            prefix=f".{target.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            json.dump(storage_state, temporary_file, ensure_ascii=False, indent=2)
            temporary_file.write("\n")
        temporary_path.chmod(0o600)
        temporary_path.replace(target)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    return target, storage_state_domains(storage_state)


def load_storage_state(path: str | Path) -> dict[str, Any]:
    """Read a Playwright storage-state JSON file for ``browser.new_context``."""
    source = Path(path).expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(f"找不到 Playwright 状态文件：{source}")
    try:
        storage_state = json.loads(source.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Playwright 状态文件不是有效的 UTF-8 JSON：{source}") from exc

    if not isinstance(storage_state, dict):
        raise ValueError(f"Playwright 状态文件必须是 JSON 对象：{source}")
    if not isinstance(storage_state.get("cookies"), list) or not isinstance(
        storage_state.get("origins"), list
    ):
        raise ValueError(
            f"Playwright 状态文件必须包含 cookies 和 origins 数组：{source}"
        )
    if any(not isinstance(cookie, dict) for cookie in storage_state["cookies"]):
        raise ValueError(f"Playwright 状态文件中的 cookies 项必须是对象：{source}")
    if any(
        not isinstance(origin, dict)
        or not isinstance(origin.get("origin"), str)
        or not isinstance(origin.get("localStorage"), list)
        for origin in storage_state["origins"]
    ):
        raise ValueError(f"Playwright 状态文件中的 origins 项格式无效：{source}")
    return storage_state


def storage_state_domains(storage_state: dict[str, Any]) -> list[str]:
    """Return the sorted hostnames represented by cookies and local storage."""
    domains: set[str] = set()
    cookies = storage_state.get("cookies", [])
    if isinstance(cookies, list):
        for cookie in cookies:
            if isinstance(cookie, dict) and isinstance(cookie.get("domain"), str):
                domain = cookie["domain"].lstrip(".").lower()
                if domain:
                    domains.add(domain)

    origins = storage_state.get("origins", [])
    if isinstance(origins, list):
        for origin in origins:
            if not isinstance(origin, dict) or not isinstance(origin.get("origin"), str):
                continue
            hostname = urlsplit(origin["origin"]).hostname
            if hostname:
                domains.add(hostname.lower())
    return sorted(domains)
