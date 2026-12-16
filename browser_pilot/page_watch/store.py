"""Persistent storage for named page watches."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any


def normalize_text(text: str) -> str:
    """Collapse visible text whitespace so formatting changes do not look semantic."""
    return " ".join(text.split())


def normalize_page_text(text: str) -> str:
    """Normalize visible text while preserving block and explicit line breaks."""
    lines = [" ".join(line.split()) for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def default_data_dir() -> Path:
    configured = os.environ.get("BROWSER_PILOT_DATA_DIR")
    if configured:
        return Path(configured).expanduser()
    data_home = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return data_home / "browser-pilot"


@dataclass(frozen=True)
class Watch:
    name: str
    url: str
    selector: str
    baseline_text: str
    baseline_captured_at: str
    baseline_screenshot: str | None = None


class WatchStore:
    """Keep watches in one small JSON file under the Browser Pilot data directory."""

    def __init__(self, data_dir: str | Path | None = None) -> None:
        self.data_dir = Path(data_dir).expanduser() if data_dir else default_data_dir()
        self.path = self.data_dir / "page-watches.json"

    def list(self) -> list[Watch]:
        return sorted(self._read(), key=lambda watch: watch.name.casefold())

    def get(self, name: str) -> Watch:
        wanted = name.casefold()
        for watch in self._read():
            if watch.name.casefold() == wanted:
                return watch
        raise KeyError(f"No page watch named {name!r}")

    def add(
        self,
        name: str,
        url: str,
        selector: str,
        text: str,
        captured_at: str,
        screenshot: str | Path | None = None,
    ) -> Watch:
        watches = self._read()
        if any(watch.name.casefold() == name.casefold() for watch in watches):
            raise ValueError(f"A page watch named {name!r} already exists")
        saved_screenshot = self._save_baseline_screenshot(name, screenshot)
        watch = Watch(
            name,
            url,
            selector,
            normalize_page_text(text),
            captured_at,
            saved_screenshot,
        )
        watches.append(watch)
        self._write(watches)
        return watch

    def accept(
        self,
        watch: Watch,
        text: str,
        captured_at: str,
        screenshot: str | Path | None = None,
    ) -> Watch:
        saved_screenshot = self._save_baseline_screenshot(watch.name, screenshot)
        accepted = Watch(
            watch.name,
            watch.url,
            watch.selector,
            normalize_page_text(text),
            captured_at,
            saved_screenshot,
        )
        self._write(
            [
                accepted if item.name.casefold() == watch.name.casefold() else item
                for item in self._read()
            ]
        )
        return accepted

    def capture_path(self, name: str, capture: str) -> Path:
        folder = self.data_dir / "captures" / _watch_key(name)
        folder.mkdir(parents=True, exist_ok=True)
        return folder / f"{capture}.png"

    def report_path(self, name: str, captured_at: str) -> Path:
        stamp = re.sub(r"[^0-9T]", "", captured_at)[:21]
        path = self.data_dir / "reports" / f"{_watch_key(name)}-{stamp}.html"
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def remove(self, name: str) -> Watch:
        watch = self.get(name)
        self._write([item for item in self._read() if item.name.casefold() != name.casefold()])
        shutil.rmtree(self.data_dir / "captures" / _watch_key(watch.name), ignore_errors=True)
        return watch

    def _read(self) -> list[Watch]:
        if not self.path.is_file():
            return []
        values = json.loads(self.path.read_text(encoding="utf-8"))
        return [Watch(**value) for value in values]

    def _write(self, watches: list[Watch]) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        content = json.dumps(
            [_as_dict(watch) for watch in watches], indent=2, ensure_ascii=False
        )
        temporary.write_text(content + "\n", encoding="utf-8")
        temporary.replace(self.path)

    def _save_baseline_screenshot(
        self, name: str, screenshot: str | Path | None
    ) -> str | None:
        if screenshot is None:
            return None
        source = Path(screenshot)
        destination = self.capture_path(name, "baseline")
        if source.resolve() != destination.resolve():
            shutil.copy2(source, destination)
        return str(destination)


def _watch_key(name: str) -> str:
    readable = re.sub(r"[^A-Za-z0-9_-]+", "-", name).strip("-").lower() or "watch"
    suffix = hashlib.sha256(name.casefold().encode("utf-8")).hexdigest()[:10]
    return f"{readable[:40]}-{suffix}"


def _as_dict(watch: Watch) -> dict[str, Any]:
    return {
        "name": watch.name,
        "url": watch.url,
        "selector": watch.selector,
        "baseline_text": watch.baseline_text,
        "baseline_captured_at": watch.baseline_captured_at,
        "baseline_screenshot": watch.baseline_screenshot,
    }
