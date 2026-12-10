"""Store page bookmarks alongside the persistent Chromium profile."""

from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import Page

from ..browser_session import browser_profile_path


@dataclass(frozen=True)
class Bookmark:
    id: str
    title: str
    url: str
    note: str | None
    saved_at: str


def bookmark_page(
    page: Page,
    note: str | None = None,
    *,
    profile: str | Path | None = None,
) -> Bookmark:
    """Save the current page title and URL in the selected browser profile."""
    url = page.url
    if not url or url == "about:blank":
        raise ValueError("当前页面没有可收藏的网址")
    bookmark = Bookmark(
        id=uuid.uuid4().hex[:8],
        title=page.title().strip(),
        url=url,
        note=note.strip() if note and note.strip() else None,
        saved_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )
    bookmarks = list_bookmarks(profile=profile)
    bookmarks.append(bookmark)
    _write_bookmarks(bookmarks, profile=profile)
    return bookmark


def list_bookmarks(*, profile: str | Path | None = None) -> list[Bookmark]:
    """Return bookmarks in the order they were saved."""
    path = _bookmarks_path(profile)
    if not path.exists():
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    rows = payload.get("bookmarks", [])
    return [Bookmark(**row) for row in rows]


def get_bookmark(
    bookmark_id: str, *, profile: str | Path | None = None
) -> Bookmark:
    """Find a bookmark by its displayed ID."""
    for bookmark in list_bookmarks(profile=profile):
        if bookmark.id == str(bookmark_id):
            return bookmark
    raise KeyError(f"找不到收藏：{bookmark_id}")


def delete_bookmark(
    bookmark_id: str, *, profile: str | Path | None = None
) -> Bookmark:
    """Delete and return a bookmark by its displayed ID."""
    bookmarks = list_bookmarks(profile=profile)
    for index, bookmark in enumerate(bookmarks):
        if bookmark.id == str(bookmark_id):
            del bookmarks[index]
            _write_bookmarks(bookmarks, profile=profile)
            return bookmark
    raise KeyError(f"找不到收藏：{bookmark_id}")


def _bookmarks_path(profile: str | Path | None) -> Path:
    return browser_profile_path(profile) / "session-bookmarks.json"


def _write_bookmarks(
    bookmarks: list[Bookmark], *, profile: str | Path | None
) -> None:
    path = _bookmarks_path(profile)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {"bookmarks": [asdict(bookmark) for bookmark in bookmarks]},
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    path.chmod(0o600)
