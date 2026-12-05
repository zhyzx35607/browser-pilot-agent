"""Command-line interface for Browser Pilot."""

from __future__ import annotations

import argparse
import shlex
import shutil
import sys
import webbrowser
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError

from .runner import RecipeError, load_recipe, run_recipe


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="browser-pilot", description="Run repeatable browser recipes"
    )
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="run a YAML recipe")
    run.add_argument("recipe", type=Path, help="path to a YAML recipe")
    run.add_argument("--url", help="URL override for the first navigation step")
    run.add_argument(
        "--out", type=Path, default=Path("results"), help="artifact output directory"
    )
    run.add_argument(
        "--headed", action="store_true", help="show Chromium while the recipe runs"
    )

    form_fill = commands.add_parser(
        "form-fill", help="fill a web form from one JSON or CSV record"
    )
    form_fill.add_argument("url", help="page containing the form")
    form_fill.add_argument(
        "--data", type=Path, required=True, help="JSON or CSV record file"
    )
    form_fill.add_argument(
        "--out", type=Path, default=Path("results"), help="artifact output directory"
    )
    form_fill.add_argument(
        "--headed", action="store_true", help="show Chromium during form review"
    )
    form_fill.add_argument(
        "--submit",
        action="store_true",
        help="submit the form after capturing the review screenshot",
    )

    inspect_form = commands.add_parser(
        "inspect-form", help="list visible form fields and write a values template"
    )
    inspect_form.add_argument("url", help="page containing the form")
    inspect_form.add_argument(
        "--output", type=Path, default=Path("form-values.json"),
        help="editable JSON template path (default: form-values.json)",
    )
    inspect_form.add_argument(
        "--profile", type=Path, help="persistent Chromium profile directory"
    )
    inspect_form.add_argument(
        "--headed", action="store_true", help="show Chromium while inspecting the form"
    )

    fill_form = commands.add_parser(
        "fill-form", help="fill labeled controls and leave the form open for review"
    )
    fill_form.add_argument("url", help="page containing the form")
    fill_form.add_argument("--values", type=Path, required=True, help="JSON values file")
    fill_form.add_argument(
        "--review", action="store_true", required=True,
        help="keep the headed browser open for review and manual submission",
    )
    fill_form.add_argument(
        "--out", type=Path, default=Path("results"), help="artifact output directory"
    )
    fill_form.add_argument(
        "--profile", type=Path, help="persistent Chromium profile directory"
    )

    extract = commands.add_parser("extract", help="run a table extraction recipe")
    extract.add_argument("recipe", type=Path, help="path to a YAML table recipe")
    extract.add_argument(
        "--out", type=Path, required=True, help="CSV or JSON output file"
    )
    extract.add_argument("--url", help="URL override for the first navigation step")
    extract.add_argument(
        "--headed", action="store_true", help="show Chromium while the recipe runs"
    )

    edit = commands.add_parser(
        "edit", help="build a table extraction recipe interactively"
    )
    edit.add_argument("url", help="page containing the table to extract")
    edit.add_argument("--out", type=Path, required=True, help="recipe YAML output path")
    edit.add_argument("--format", choices=("csv", "json", "both"), default="csv")
    edit.add_argument(
        "--headless", action="store_true", help="hide Chromium during table selection"
    )

    table_export = commands.add_parser(
        "table-export", help="preview and export a rendered HTML table"
    )
    table_export.add_argument("url", help="page containing one or more HTML tables")
    table_export.add_argument(
        "--out", type=Path, default=Path("table-export.csv"),
        help="CSV or JSON output path (default: table-export.csv)",
    )
    table_export.add_argument(
        "--next-selector", "--next", dest="next_selector",
        help="CSS selector for the next-page button",
    )
    table_export.add_argument(
        "--max-pages", "--pages", dest="max_pages", type=int, default=1,
        help="maximum pages to visit (default: 1)",
    )
    table_export.add_argument(
        "--profile", type=Path,
        help="persistent Chromium profile directory (or set BROWSER_PILOT_PROFILE)",
    )
    browser_visibility = table_export.add_mutually_exclusive_group()
    browser_visibility.add_argument(
        "--headed", action="store_true", help="show Chromium during selection and export"
    )
    browser_visibility.add_argument(
        "--headless", action="store_true", help="hide Chromium during selection and export"
    )

    demo = commands.add_parser("demo", help="run the local form demonstration")
    demo.add_argument("--out", type=Path, default=Path("results"), help="artifact output directory")
    demo.add_argument("--headed", action="store_true", help="show Chromium while the demo runs")

    record = commands.add_parser("record", help="record browser actions as an editable YAML recipe")
    record.add_argument("url", help="starting page URL")
    record.add_argument(
        "--output", type=Path, default=Path("recipe.yaml"), help="recipe file to write"
    )

    compare = commands.add_parser(
        "compare-pages", help="compare page screenshots and write an offline visual report"
    )
    compare.add_argument("url", help="URL to capture for comparison")
    source = compare.add_mutually_exclusive_group(required=True)
    source.add_argument("--compare-url", help="second URL to capture at matching viewports")
    source.add_argument(
        "--baseline", type=Path,
        help="saved PNG screenshot or directory containing desktop.png/mobile.png",
    )
    compare.add_argument("--out", type=Path, required=True, help="comparison output directory")
    selection = compare.add_mutually_exclusive_group()
    selection.add_argument("--selector", help="capture only the element matching this CSS selector")
    selection.add_argument(
        "--region", type=_parse_region, help="capture a viewport region as x,y,width,height"
    )
    compare.add_argument(
        "--enable-animations", action="store_true", help="leave page animations enabled during capture"
    )
    compare.add_argument("--launch", action="store_true", help="open the generated report in a browser")

    watch = commands.add_parser("watch", help="save and check visible page sections")
    watch_commands = watch.add_subparsers(dest="watch_command", required=True)

    watch_add = watch_commands.add_parser("add", help="save a page section and its initial baseline")
    watch_add.add_argument("name", help="name for this watch")
    watch_add.add_argument("url", help="page URL")
    watch_add.add_argument("--selector", required=True, help="CSS selector for the visible content")
    watch_add.add_argument("--screenshot", action="store_true", help="save an optional baseline screenshot")
    watch_add.add_argument("--headed", action="store_true", help="show Chromium while capturing")
    watch_add.add_argument("--profile", type=Path, help="persistent Chromium profile directory")

    watch_commands.add_parser("list", help="list saved page watches")

    watch_check = watch_commands.add_parser("check", help="compare a page section with its accepted baseline")
    watch_check.add_argument("name", help="saved watch name")
    watch_check.add_argument("--screenshot", action="store_true", help="include an optional current screenshot")
    watch_check.add_argument("--report", type=Path, help="HTML report path (defaults to the Browser Pilot data directory)")
    watch_check.add_argument("--headed", action="store_true", help="show Chromium while capturing")
    watch_check.add_argument("--profile", type=Path, help="persistent Chromium profile directory")

    watch_accept = watch_commands.add_parser("accept", help="accept the current content as the new baseline")
    watch_accept.add_argument("name", help="saved watch name")
    watch_accept.add_argument("--screenshot", action="store_true", help="save the accepted baseline screenshot")
    watch_accept.add_argument("--headed", action="store_true", help="show Chromium while capturing")
    watch_accept.add_argument("--profile", type=Path, help="persistent Chromium profile directory")

    watch_remove = watch_commands.add_parser("remove", help="remove a saved page watch")
    watch_remove.add_argument("name", help="saved watch name")

    download_links = commands.add_parser(
        "download-links", help="preview and download files linked from a page"
    )
    download_links.add_argument("url", help="page containing file links")
    download_links.add_argument(
        "--out", type=Path, default=Path("downloads"), help="directory for downloaded files"
    )
    download_links.add_argument(
        "--profile",
        type=Path,
        help="persistent Chromium profile (shared with other browser commands)",
    )
    download_links.add_argument(
        "--name", "--filename", dest="name_filter", help="keep links whose text or filename contains this text"
    )
    download_links.add_argument(
        "--type", dest="type_filter", help="keep links matching this file extension, such as pdf or csv"
    )
    download_links.add_argument(
        "--select", help="download numbered links (for example 1,3); omit to choose interactively"
    )
    download_links.add_argument(
        "--preview", action="store_true", help="show matching links without downloading"
    )
    download_links.add_argument(
        "--headed", action="store_true", help="show Chromium (use this to establish a login)"
    )

    downloads = commands.add_parser(
        "downloads", help="preview and save selected files from a page using your browser session"
    )
    downloads.add_argument("url", help="page containing downloadable links")
    downloads.add_argument(
        "--out", type=Path, default=Path("downloads"), help="directory for downloaded files and manifest.csv"
    )
    downloads.add_argument(
        "--profile", type=Path,
        help="persistent Chromium profile (shared with other browser commands)",
    )
    download_choice = downloads.add_mutually_exclusive_group()
    download_choice.add_argument(
        "--select", help="download numbered links (for example 1,3); omit to choose interactively"
    )
    download_choice.add_argument(
        "--pattern", help="download filenames matching a case-insensitive glob, such as '*invoice*.pdf'"
    )
    downloads.add_argument(
        "--preview", action="store_true", help="list matching links without downloading"
    )
    downloads.add_argument(
        "--headed", action="store_true", help="show Chromium so you can establish a login"
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        if args.command == "run":
            result = run_recipe(args.recipe, url=args.url, out=args.out, headed=args.headed)
        elif args.command == "extract":
            output_file = args.out.expanduser().resolve()
            result = run_recipe(
                args.recipe,
                url=args.url or _local_recipe_url(args.recipe),
                out=output_file.parent,
                headed=args.headed,
                output_file=output_file,
            )
        elif args.command == "edit":
            from .table_editor import create_table_recipe

            recipe_path = create_table_recipe(
                args.url,
                args.out,
                output_format=args.format,
                headed=not args.headless,
            )
            print(f"Saved recipe to {recipe_path}")
            return 0
        elif args.command == "compare-pages":
            return _run_page_comparison(args)
        elif args.command == "inspect-form":
            from .form_fill.command import inspect_form

            result = inspect_form(
                args.url,
                values_path=args.output,
                headed=args.headed,
                profile=args.profile,
            )
            for field in result["fields"]:
                option_list = ", ".join(
                    option["label"] or option["value"] for option in field["options"]
                )
                description = f"{field['key']} ({field['type']})"
                if option_list:
                    description += f" — {option_list}"
                print(description)
            print(f"Values template: {result['template']}")
            return 0
        elif args.command == "fill-form":
            from .form_fill.command import run_reviewable_form_fill

            def print_plan(plan: dict[str, object]) -> None:
                matched = plan["matched"]
                values = plan["values"]
                print("Proposed mapping:")
                if isinstance(matched, dict):
                    for source, destination in matched.items():
                        value = values.get(source) if isinstance(values, dict) else ""
                        print(f"  {source} → {destination}: {value}")
                if not matched:
                    print("  none")
                unmatched = plan["unmatched"]
                if unmatched:
                    print("Unmatched values:")
                    for field in unmatched:
                        print(f"  {field}")
                ambiguous = plan["ambiguous"]
                if isinstance(ambiguous, dict):
                    for field, candidates in ambiguous.items():
                        print(f"Ambiguous value {field!r}. Select one key from the template:")
                        for candidate in candidates:
                            print(f"  {candidate}")

            def select_field(source: str, candidates: list[str]) -> str | None:
                print(f"Select a field for {source!r} or press Enter to leave it unmatched:")
                for index, candidate in enumerate(candidates, start=1):
                    print(f"  {index}. {candidate}")
                try:
                    choice = input("Field number or exact key: ").strip()
                except EOFError:
                    return None
                if choice.isdigit() and 1 <= int(choice) <= len(candidates):
                    return candidates[int(choice) - 1]
                return next(
                    (candidate for candidate in candidates if candidate.casefold() == choice.casefold()),
                    None,
                )

            result = run_reviewable_form_fill(
                args.url,
                args.values,
                out=args.out,
                profile=args.profile,
                on_plan=print_plan,
                on_field_selection=select_field,
            )
            print(f"Screenshot: {result['screenshot']}")
            print("Form was not submitted. Review it in Chromium and submit manually if desired.")
            return 0
        elif args.command == "form-fill":
            from .form_fill.command import run_form_fill

            def print_review(result: dict[str, object]) -> None:
                matched = result["matched"]
                values = result["values"]
                if isinstance(matched, dict):
                    for field, label in matched.items():
                        value = values.get(field) if isinstance(values, dict) else ""
                        print(f"Matched {field} ({label}): {value}")
                    if not matched:
                        print("Matched fields: none")
                else:
                    for field in matched:
                        print(f"Matched {field}")

                unmatched = result["unmatched"]
                if unmatched:
                    fields = ", ".join(str(field) for field in unmatched)
                    print(f"Unmatched fields: {fields}")
                else:
                    print("Unmatched fields: none")
                print(f"Screenshot: {result['screenshot']}", flush=True)

            result = run_form_fill(
                args.data,
                args.url,
                args.out,
                headed=args.headed,
                submit=args.submit,
                pause=not args.submit,
                on_review=print_review,
            )
            if result["submitted"]:
                print("Form submitted.")
            else:
                print("Form was not submitted.")
            return 0
        elif args.command == "table-export":
            from .table_export.command import run_table_export

            result = run_table_export(
                args.url,
                args.out,
                next_selector=args.next_selector,
                max_pages=args.max_pages,
                headed=args.headed,
                profile=args.profile,
            )
            output_format = result["output"].suffix.lstrip(".").upper()
            print(
                f"Collected {result['pages']} page(s) and "
                f"{result['rows']} row(s). {output_format}: {result['output']}"
            )
            print(f"Source-page manifest: {result['summary']}")
            for index, source_url in enumerate(result["source_urls"], start=1):
                print(f"  {index}. {source_url}")
            return 0
        elif args.command == "record":
            from .recorder.session import capture_session

            result = capture_session(args.url, args.output, headed=True)
            print(f"Saved {result['recipe']}")
            print("Captured actions:")
            for index, action in enumerate(result["actions"], start=1):
                print(f"  {index}. {action['description']}")
            recipe_path = shlex.quote(str(args.output))
            print(f"Replay: browser-pilot run {recipe_path} --out results")
            return 0
        elif args.command == "watch":
            return _run_page_watch(args)
        elif args.command == "downloads":
            from .download_collector.command import run_downloads

            result = run_downloads(
                args.url,
                out=args.out,
                profile=args.profile,
                selection=args.select,
                filename_pattern=args.pattern,
                preview=args.preview,
                headed=args.headed,
            )
            return 1 if result["failed"] else 0
        elif args.command == "download-links":
            from .linked_downloads.command import run_linked_downloads

            result = run_linked_downloads(
                args.url,
                out=args.out,
                profile=args.profile,
                name_filter=args.name_filter,
                type_filter=args.type_filter,
                selection=args.select,
                preview=args.preview,
                headed=args.headed,
            )
            return 1 if result["failed"] else 0
        else:
            from .demo import run_demo

            result = run_demo(headed=args.headed, out=args.out)
        print(f"Completed {result['recipe']}. Report: {result['report']}")
        for name, counts in result.get("extraction_counts", {}).items():
            print(
                f"Extracted {counts['extracted']} rows from {name}; "
                f"skipped {counts['skipped']} rows"
            )
        for artifact in result.get("artifacts", []):
            print(f"Saved {artifact}")
        return 0
    except (
        RecipeError,
        FileNotFoundError,
        KeyError,
        PlaywrightError,
        RuntimeError,
        ValueError,
        OSError,
    ) as exc:
        print(f"browser-pilot: {exc}", file=sys.stderr)
        return 2


def _run_page_watch(args: argparse.Namespace) -> int:
    from .page_watch.capture import capture_page_content
    from .page_watch.report import write_watch_report
    from .page_watch.store import WatchStore, normalize_text

    store = WatchStore()
    if args.watch_command == "list":
        watches = store.list()
        if not watches:
            print("No page watches saved.")
            return 0
        for watch in watches:
            print(
                f"{watch.name}  {watch.url}  {watch.selector}  "
                f"{watch.baseline_captured_at}  {_preview(watch.baseline_text, 80)}"
            )
        return 0

    if args.watch_command == "remove":
        removed = store.remove(args.name)
        print(f"Removed page watch {removed.name!r}.")
        return 0

    if args.watch_command == "add":
        pending = store.capture_path(args.name, "initial-pending") if args.screenshot else None
        result = capture_page_content(
            args.url,
            args.selector,
            screenshot_path=pending,
            headed=args.headed,
            profile_dir=args.profile,
        )
        if result.status != "ok":
            status = "missing element" if result.status == "missing" else "page-load failure"
            print(f"Status: {status}", file=sys.stderr)
            if result.error:
                print(result.error, file=sys.stderr)
            return 1 if result.status == "missing" else 2
        assert result.text is not None
        try:
            watch = store.add(
                args.name,
                args.url,
                args.selector,
                normalize_text(result.text),
                result.captured_at,
                result.screenshot,
            )
        finally:
            if pending is not None:
                pending.unlink(missing_ok=True)
        print(f"Saved page watch {watch.name!r}.")
        print(f"URL: {watch.url}")
        print(f"Selector: {watch.selector}")
        print(f"Initial content preview ({watch.baseline_captured_at}): {_preview(watch.baseline_text)}")
        return 0

    watch = store.get(args.name)
    if args.watch_command == "accept":
        take_screenshot = args.screenshot or watch.baseline_screenshot is not None
        pending = store.capture_path(watch.name, "accept-pending") if take_screenshot else None
        result = capture_page_content(
            watch.url,
            watch.selector,
            screenshot_path=pending,
            headed=args.headed,
            profile_dir=args.profile,
        )
        if result.status != "ok":
            status = "missing element" if result.status == "missing" else "page-load failure"
            print(f"Status: {status}; accepted baseline was left unchanged.", file=sys.stderr)
            if result.error:
                print(result.error, file=sys.stderr)
            return 1 if result.status == "missing" else 2
        assert result.text is not None
        try:
            accepted = store.accept(
                watch,
                normalize_text(result.text),
                result.captured_at,
                result.screenshot,
            )
        finally:
            if pending is not None:
                pending.unlink(missing_ok=True)
        print(f"Accepted new baseline for {accepted.name!r} ({accepted.baseline_captured_at}).")
        print(f"Content: {_preview(accepted.baseline_text)}")
        return 0

    if args.watch_command == "check":
        screenshot = store.capture_path(watch.name, "check") if args.screenshot else None
        result = capture_page_content(
            watch.url,
            watch.selector,
            screenshot_path=screenshot,
            headed=args.headed,
            profile_dir=args.profile,
        )
        current_text = normalize_text(result.text) if result.status == "ok" and result.text is not None else None
        if result.status == "missing":
            status = "missing element"
        elif result.status == "load-failed":
            status = "page-load failure"
        else:
            status = "changed" if current_text != watch.baseline_text else "unchanged"

        report_path = args.report.expanduser().resolve() if args.report else store.report_path(
            watch.name, result.captured_at
        )
        write_watch_report(
            report_path,
            name=watch.name,
            url=watch.url,
            selector=watch.selector,
            status=status,
            baseline_text=watch.baseline_text,
            current_text=current_text,
            baseline_captured_at=watch.baseline_captured_at,
            current_captured_at=result.captured_at,
            error=result.error,
            before_screenshot=watch.baseline_screenshot,
            after_screenshot=result.screenshot if result.status == "ok" else None,
        )
        print(f"Status: {status}")
        print(f"Watch: {watch.name}")
        print(f"URL: {watch.url}")
        print(f"Selector: {watch.selector}")
        print(f"Before ({watch.baseline_captured_at}): {_preview(watch.baseline_text)}")
        if current_text is None:
            message = result.error or "The selected element was not available."
            print(f"After ({result.captured_at}): unavailable — {message}")
        else:
            print(f"After ({result.captured_at}): {_preview(current_text)}")
        print(f"HTML report: {report_path}")
        if status == "missing element":
            return 1
        if status == "page-load failure":
            return 2
        return 0

    raise ValueError(f"Unknown page watch command: {args.watch_command}")


def _preview(text: str, limit: int = 500) -> str:
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def _parse_region(value: str) -> tuple[int, int, int, int]:
    try:
        coordinates = tuple(int(part.strip()) for part in value.split(","))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("region must be x,y,width,height integers") from exc
    if len(coordinates) != 4 or coordinates[2] <= 0 or coordinates[3] <= 0:
        raise argparse.ArgumentTypeError("region must be x,y,width,height with positive size")
    if coordinates[0] < 0 or coordinates[1] < 0:
        raise argparse.ArgumentTypeError("region x and y must be zero or greater")
    return coordinates  # type: ignore[return-value]


def _png_dimensions(path: Path) -> tuple[int, int]:
    with path.open("rb") as image:
        header = image.read(24)
    if len(header) < 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
        raise ValueError(f"Baseline must be a PNG screenshot: {path}")
    return int.from_bytes(header[16:20], "big"), int.from_bytes(header[20:24], "big")


def _crop_baseline(
    baseline_path: Path,
    viewport: tuple[int, int],
    selected_region: tuple[int, int, int, int] | None,
    captured_size: tuple[int, int],
) -> None:
    """Crop a full-viewport baseline to match a cropped selector/region capture."""
    baseline_size = _png_dimensions(baseline_path)
    if selected_region is None or baseline_size == captured_size:
        if baseline_size != captured_size:
            raise ValueError(
                f"Baseline is {baseline_size[0]}x{baseline_size[1]}, but capture is "
                f"{captured_size[0]}x{captured_size[1]}"
            )
        return
    if baseline_size != viewport:
        raise ValueError(
            f"Selected capture is {captured_size[0]}x{captured_size[1]}; baseline must be "
            f"the full {viewport[0]}x{viewport[1]} viewport or an already-cropped matching image"
        )
    from PIL import Image

    x, y, width, height = selected_region
    with Image.open(baseline_path) as baseline:
        cropped = baseline.crop((x, y, x + width, y + height))
        cropped.save(baseline_path)


def _run_page_comparison(args: argparse.Namespace) -> int:
    from .page_compare.capture import VIEWPORTS, capture_page, compare_images
    from .page_compare.report import write_report

    output = args.out.expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)
    viewports: list[tuple[str, tuple[int, int], Path | None]] = []
    if args.compare_url:
        viewports = [(name, size, None) for name, size in VIEWPORTS.items()]
    elif args.baseline.is_dir():
        for name in VIEWPORTS:
            candidate = args.baseline / f"{name}.png"
            if candidate.is_file():
                viewports.append((name, _png_dimensions(candidate), candidate))
        if not viewports:
            raise ValueError("Baseline directory must contain desktop.png and/or mobile.png")
    else:
        baseline = args.baseline.expanduser().resolve()
        if not baseline.is_file():
            raise FileNotFoundError(f"Baseline image not found: {baseline}")
        dimensions = _png_dimensions(baseline)
        name = next((key for key, value in VIEWPORTS.items() if value == dimensions), "baseline")
        viewports = [(name, dimensions, baseline)]

    comparisons: list[dict[str, object]] = []
    for name, size, baseline in viewports:
        before_path = output / name / "before.png"
        after_path = output / name / "after.png"
        diff_path = output / name / "diff.png"
        for path in (before_path, after_path, diff_path):
            path.parent.mkdir(parents=True, exist_ok=True)

        before_capture = None
        if baseline is None:
            before_capture = capture_page(
                args.url, before_path, size, selector=args.selector, region=args.region,
                disable_animations=not args.enable_animations,
            )
            before_label = "first URL"
        else:
            if baseline.resolve() != before_path.resolve():
                shutil.copy2(baseline, before_path)
            before_label = "saved baseline"
        after_capture = capture_page(
            args.compare_url or args.url, after_path, size, selector=args.selector,
            region=args.region, disable_animations=not args.enable_animations,
        )
        if baseline is not None and (args.selector or args.region):
            target_region = after_capture.get("region") or args.region
            captured_size = (int(after_capture["width"]), int(after_capture["height"]))
            _crop_baseline(before_path, size, target_region, captured_size)
        image_result = compare_images(before_path, after_path, diff_path)
        width, height = image_result.get("dimensions", (image_result["width"], image_result["height"]))
        before_region = (
            before_capture.get("region") if before_capture is not None else (after_capture.get("region") or args.region)
        )
        after_region = after_capture.get("region") or args.region
        if args.selector:
            selection = {"kind": f"CSS selector {args.selector!r}", "before": before_region, "after": after_region}
        else:
            selection = after_region
        comparisons.append({
            "label": name,
            "before": before_path,
            "after": after_path,
            "diff": diff_path,
            "changed_pixels": image_result["changed_pixels"],
            "total_pixels": image_result["total_pixels"],
            "dimensions": (width, height),
            "selection": selection,
        })
        print(
            f"{name}: {image_result['changed_pixels']:,} changed pixels of "
            f"{image_result['total_pixels']:,}; compared {before_label} with "
            f"{args.compare_url or args.url}"
        )

    report = write_report(comparisons, output / "report.html")
    print(f"Visual difference report: {report}")
    if args.launch:
        try:
            opened = webbrowser.open(report.as_uri())
        except webbrowser.Error:
            opened = False
        if opened:
            print("Opened report in your browser.")
        else:
            print(f"No desktop browser is available; open {report} to view the report.")
    return 0


def _local_recipe_url(recipe_path: Path) -> str | None:
    """Resolve a recipe-relative fixture path for the extract smoke workflow."""
    recipe = load_recipe(recipe_path)
    for step in recipe["steps"]:
        if "navigate" not in step:
            continue
        target = str(step["navigate"].get("url", ""))
        if not target or "://" in target or target.startswith("{{"):
            return None
        candidate = (recipe_path.expanduser().resolve().parent / target).resolve()
        if candidate.is_file():
            return candidate.as_uri()
        return None
    return None


if __name__ == "__main__":
    raise SystemExit(main())
