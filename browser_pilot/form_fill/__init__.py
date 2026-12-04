"""Fill a visible web form from one JSON or CSV record."""

from .command import inspect_form, run_form_fill, run_reviewable_form_fill

__all__ = ["inspect_form", "run_form_fill", "run_reviewable_form_fill"]
