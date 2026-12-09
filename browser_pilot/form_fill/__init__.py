"""Fill visible web forms from JSON records or CSV batches."""

from .command import (
    inspect_form,
    preview_form_fill_csv,
    run_form_fill,
    run_form_fill_csv,
    run_reviewable_form_fill,
)

__all__ = [
    "inspect_form",
    "preview_form_fill_csv",
    "run_form_fill",
    "run_form_fill_csv",
    "run_reviewable_form_fill",
]
