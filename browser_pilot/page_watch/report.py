"""Write standalone HTML reports for a page watch check."""

from __future__ import annotations

import base64
from html import escape
from pathlib import Path


def write_watch_report(
    path: str | Path,
    *,
    name: str,
    url: str,
    selector: str,
    status: str,
    baseline_text: str | None,
    current_text: str | None,
    baseline_captured_at: str,
    current_captured_at: str,
    error: str | None = None,
    before_screenshot: str | Path | None = None,
    after_screenshot: str | Path | None = None,
) -> Path:
    """Write a report with escaped text and embedded optional screenshots."""
    report_path = Path(path).expanduser().resolve()
    report_path.parent.mkdir(parents=True, exist_ok=True)

    def content_section(
        title: str, text: str | None, captured_at: str, screenshot: str | Path | None
    ) -> str:
        content = escape(text) if text is not None else "No content captured."
        image = ""
        if screenshot is not None:
            image_path = Path(screenshot).expanduser()
            encoded = base64.b64encode(image_path.read_bytes()).decode("ascii")
            image = (
                f'<img class="capture" src="data:image/png;base64,{encoded}" '
                f'alt="{escape(title, quote=True)} screenshot">'
            )
        return (
            f"<section><h2>{escape(title)}</h2>"
            f"<p class=\"time\">Captured {escape(captured_at)}</p>"
            f"<pre>{content}</pre>{image}</section>"
        )

    error_section = (
        f'<p class="error">{escape(error)}</p>' if error is not None else ""
    )
    document = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Page watch: {escape(name)}</title>
  <style>
    :root {{ color-scheme: light; font: 16px/1.5 system-ui, sans-serif; color: #172335; background: #f3f5f8; }}
    body {{ max-width: 960px; margin: 0 auto; padding: 28px; }}
    main {{ background: white; border: 1px solid #dbe2ea; border-radius: 12px; padding: 24px; }}
    h1 {{ margin: 0 0 8px; }} h2 {{ margin-bottom: 4px; }}
    .status {{ display: inline-block; padding: 3px 10px; border-radius: 999px; background: #e7edf5; font-weight: 700; }}
    .details, .time {{ color: #536176; overflow-wrap: anywhere; }}
    pre {{ white-space: pre-wrap; overflow-wrap: anywhere; padding: 14px; background: #f5f7fa; border-radius: 8px; }}
    .error {{ color: #a32121; }} .capture {{ display: block; max-width: 100%; height: auto; border: 1px solid #dbe2ea; }}
    section {{ margin-top: 24px; }}
  </style>
</head>
<body><main>
  <h1>Page watch: {escape(name)}</h1>
  <p class="status">{escape(status)}</p>
  <p class="details">URL: {escape(url)}<br>Selector: {escape(selector)}</p>
  {error_section}
  {content_section("Accepted baseline", baseline_text, baseline_captured_at, before_screenshot)}
  {content_section("Current page", current_text, current_captured_at, after_screenshot)}
</main></body>
</html>
"""
    report_path.write_text(document, encoding="utf-8")
    return report_path
