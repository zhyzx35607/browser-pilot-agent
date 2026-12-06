"""Collect downloadable files from a page using Browser Pilot's browser session."""

from .command import run_downloads, select_links, unique_filename, write_manifest

__all__ = ["run_downloads", "select_links", "unique_filename", "write_manifest"]
