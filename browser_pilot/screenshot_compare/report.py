"""Write an offline HTML report for a screenshot comparison."""

from __future__ import annotations

from html import escape
from pathlib import Path
from typing import Any

from .studio import render_comparison_picker


def write_report(comparison: dict[str, Any], path: str | Path) -> Path:
    report_path = Path(path).expanduser().resolve()
    report_path.parent.mkdir(parents=True, exist_ok=True)
    images: dict[str, str] = {}
    for key in ("before", "after", "side_by_side", "diff"):
        image = Path(comparison[key]).resolve()
        if not image.is_relative_to(report_path.parent):
            raise ValueError("比较图片必须保存在报告目录中")
        images[key] = escape(image.relative_to(report_path.parent).as_posix(), quote=True)
    changed = int(comparison["changed_pixels"])
    total = int(comparison["total_pixels"])
    percent = changed * 100 / total if total else 0
    bounds = comparison.get("changed_bounds")
    if bounds is None:
        changed_region = "没有检测到高亮像素。"
    else:
        left, top, right, bottom = (int(value) for value in bounds)
        changed_region = (
            "高亮像素包围范围："
            f"x={left}，y={top}，宽={right - left}，高={bottom - top}。"
        )
    before_width, before_height = comparison["before_dimensions"]
    after_width, after_height = comparison["after_dimensions"]
    document = f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>网页截图比较</title>
  <style>
    :root {{ color-scheme: light; font: 16px/1.5 system-ui, sans-serif; color: #20252b; background: #f3f5f7; }}
    * {{ box-sizing: border-box; }} body {{ max-width: 1440px; margin: 0 auto; padding: 28px; }}
    h1 {{ margin: 0 0 8px; }} p {{ color: #56616b; }}
    .summary {{ padding: 14px 18px; background: #fff; border: 1px solid #dce1e6; border-radius: 10px; }}
    figure {{ margin: 22px 0; }} figcaption {{ margin-bottom: 8px; font-weight: 650; }}
    img {{ display: block; max-width: 100%; height: auto; border: 1px solid #dce1e6; background: white; }}
    .pair {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; align-items: start; }}
    @media (max-width: 700px) {{ body {{ padding: 14px; }} .pair {{ grid-template-columns: 1fr; }} }}
  </style>
</head>
<body>
  <h1>网页截图比较</h1>
  <p>红色标记表示截图中的可见像素变化；变化比例不代表变化的语义或严重程度。</p>
  <p class="summary">前一次：{before_width} × {before_height}；后一次：{after_width} × {after_height}。<br>检测到 <strong>{changed:,}</strong> 个变化像素，共 {total:,} 个像素（{percent:.2f}%）。<br>{changed_region}</p>
  {render_comparison_picker()}
  <figure><figcaption>并排查看</figcaption><img src="{images['side_by_side']}" alt="前后截图并排比较"></figure>
  <div class="pair">
    <figure><figcaption>前一次截图</figcaption><img src="{images['before']}" alt="前一次网页截图"></figure>
    <figure><figcaption>后一次截图</figcaption><img src="{images['after']}" alt="后一次网页截图"></figure>
  </div>
  <figure><figcaption>变化标记图</figcaption><img src="{images['diff']}" alt="红色标记页面变化的差异图"></figure>
</body>
</html>
"""
    report_path.write_text(document, encoding="utf-8")
    return report_path
