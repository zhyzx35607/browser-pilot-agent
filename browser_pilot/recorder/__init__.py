"""Capture browser interactions as editable Browser Pilot recipes."""

from .serialization import serialize_recipe
from .session import capture_session

__all__ = ["capture_session", "serialize_recipe"]
