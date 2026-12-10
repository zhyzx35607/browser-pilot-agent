"""Bookmarks saved from a Browser Pilot Playwright session."""

from .store import (
    Bookmark,
    bookmark_page,
    delete_bookmark,
    get_bookmark,
    list_bookmarks,
)

__all__ = [
    "Bookmark",
    "bookmark_page",
    "delete_bookmark",
    "get_bookmark",
    "list_bookmarks",
]
