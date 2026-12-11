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
