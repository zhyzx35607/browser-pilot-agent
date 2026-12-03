"""Command-line interface for Browser Pilot."""

from __future__ import annotations

import argparse
import shlex
import sys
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

    demo = commands.add_parser("demo", help="run the local form demonstration")
    demo.add_argument("--out", type=Path, default=Path("results"), help="artifact output directory")
    demo.add_argument("--headed", action="store_true", help="show Chromium while the demo runs")

    record = commands.add_parser("record", help="record browser actions as an editable YAML recipe")
    record.add_argument("url", help="starting page URL")
    record.add_argument(
        "--output", type=Path, default=Path("recipe.yaml"), help="recipe file to write"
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
            print(f"Saved table recipe {recipe_path}")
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
        PlaywrightError,
        RuntimeError,
        ValueError,
    ) as exc:
        print(f"browser-pilot: {exc}", file=sys.stderr)
        return 2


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
