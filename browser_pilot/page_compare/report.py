"""Write a self-contained, offline HTML report for page comparisons."""

from __future__ import annotations

from html import escape
from pathlib import Path
from typing import Any


def write_report(comparisons: list[dict[str, Any]], path: str | Path) -> Path:
    """Create a report with side-by-side images, an opacity slider, and pixel diffs."""
    report_path = Path(path).resolve()
    report_path.parent.mkdir(parents=True, exist_ok=True)
    sections: list[str] = []
    for index, comparison in enumerate(comparisons):
        before = Path(comparison["before"]).resolve()
        after = Path(comparison["after"]).resolve()
        diff = Path(comparison["diff"]).resolve()
        for image in (before, after, diff):
            if not image.is_relative_to(report_path.parent):
                raise ValueError("Report images must be stored beside the report")
        before_ref = escape(before.relative_to(report_path.parent).as_posix(), quote=True)
        after_ref = escape(after.relative_to(report_path.parent).as_posix(), quote=True)
        diff_ref = escape(diff.relative_to(report_path.parent).as_posix(), quote=True)
        label = escape(str(comparison["label"]))
        changed = int(comparison["changed_pixels"])
        total = int(comparison["total_pixels"])
        percent = changed * 100 / total if total else 0
        width, height = comparison["dimensions"]
        selection = comparison.get("selection")
        selection_note = ""
        if isinstance(selection, dict):
            before_region = selection.get("before")
            after_region = selection.get("after")
            kind = escape(str(selection.get("kind", "selected")))

            def describe_region(region: Any) -> str:
                if not region:
                    return "not available"
                x, y, selected_width, selected_height = region
                return f"x={x}, y={y}, width={selected_width}, height={selected_height}"

            selection_note = (
                f" Selected page region ({kind}): before {describe_region(before_region)}; "
                f"after {describe_region(after_region)}."
            )
        elif selection:
            x, y, selected_width, selected_height = selection
            selection_note = (
                f" Selected viewport region: x={x}, y={y}, "
                f"width={selected_width}, height={selected_height}."
            )
        sections.append(
            f"""<section class="comparison">
  <h2>{label} <span>({width} × {height})</span></h2>
  <p class="summary">Pixel comparison marked <strong>{changed:,}</strong> changed pixels out of {total:,} ({percent:.2f}%). This describes visible pixel differences and does not infer their meaning.{escape(selection_note)}</p>
  <div class="images">
    <figure><figcaption>Before</figcaption><img src="{before_ref}" alt="Before screenshot for {label}"></figure>
    <figure><figcaption>After</figcaption><img src="{after_ref}" alt="After screenshot for {label}"></figure>
  </div>
  <div class="overlay-control">
    <label for="opacity-{index}">Overlay opacity <output id="value-{index}">50%</output></label>
    <input id="opacity-{index}" type="range" min="0" max="100" value="50" aria-label="Overlay opacity for {label}">
  </div>
  <figure class="overlay-figure">
    <figcaption>Adjustable overlay</figcaption>
    <div class="overlay"><img src="{before_ref}" alt=""><img class="after-layer" src="{after_ref}" alt="Overlay of after screenshot"></div>
  </figure>
  <figure class="diff-figure"><figcaption>Highlighted changed pixels</figcaption><img src="{diff_ref}" alt="Pixel difference image for {label}"></figure>
</section>
<script>
  (() => {{
    const slider = document.getElementById('opacity-{index}');
    const image = document.querySelectorAll('.comparison')[{index}].querySelector('.after-layer');
    const value = document.getElementById('value-{index}');
    slider.addEventListener('input', () => {{
      image.style.opacity = Number(slider.value) / 100;
      value.value = slider.value + '%';
      value.textContent = slider.value + '%';
    }});
  }})();
</script>"""
        )

    document = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Browser Pilot visual comparison</title>
  <style>
    :root {{ color-scheme: light; font: 16px/1.5 system-ui, sans-serif; color: #182230; background: #f3f5f8; }}
    body {{ max-width: 1320px; margin: 0 auto; padding: 28px; }}
    h1 {{ margin: 0 0 8px; }}
    .intro {{ color: #485466; margin: 0 0 26px; }}
    .comparison {{ background: white; border: 1px solid #dce2e9; border-radius: 12px; padding: 22px; margin: 20px 0; box-shadow: 0 2px 8px #12233b0a; }}
    h2 {{ margin: 0 0 4px; }} h2 span {{ color: #627086; font-size: .8em; font-weight: 400; }}
    .summary {{ color: #35445a; }}
    .images {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; }}
    figure {{ margin: 0; min-width: 0; }} figcaption {{ font-weight: 650; margin: 4px 0 8px; }}
    .images img, .diff-figure img {{ display: block; width: 100%; height: auto; border: 1px solid #c8d0da; background: #eef1f5; }}
    .overlay-control {{ display: flex; gap: 18px; align-items: center; margin: 20px 0 8px; }}
    .overlay-control label {{ font-weight: 650; }} .overlay-control input {{ width: min(420px, 60vw); }}
    .overlay {{ position: relative; width: min(100%, 960px); line-height: 0; border: 1px solid #c8d0da; background: #eef1f5; }}
    .overlay img {{ display: block; width: 100%; height: auto; }} .overlay .after-layer {{ position: absolute; inset: 0; opacity: .5; }}
    .diff-figure {{ margin-top: 18px; }} .diff-figure img {{ width: min(100%, 960px); }}
    @media (max-width: 700px) {{ body {{ padding: 14px; }} .comparison {{ padding: 14px; }} .images {{ grid-template-columns: 1fr; }} }}
  </style>
</head>
<body>
  <h1>Browser Pilot visual comparison</h1>
  <p class="intro">Screenshots and a pixel-level difference view for review. Pixel changes show visual differences only; they are not semantic judgments.</p>
  {''.join(sections)}
</body>
</html>
"""
    report_path.write_text(document, encoding="utf-8")
    return report_path
