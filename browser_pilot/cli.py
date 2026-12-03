"""Command-line interface for Browser Pilot."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError

from .runner import RecipeError, run_recipe


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="browser-pilot", description="Run repeatable browser recipes")
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="run a YAML recipe")
    run.add_argument("recipe", type=Path, help="path to a YAML recipe")
    run.add_argument("--url", help="URL override for the first navigation step")
    run.add_argument("--out", type=Path, default=Path("results"), help="artifact output directory")
    run.add_argument("--headed", action="store_true", help="show Chromium while the recipe runs")

    demo = commands.add_parser("demo", help="run the local form demonstration")
    demo.add_argument("--out", type=Path, default=Path("results"), help="artifact output directory")
    demo.add_argument("--headed", action="store_true", help="show Chromium while the demo runs")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        if args.command == "run":
            result = run_recipe(args.recipe, url=args.url, out=args.out, headed=args.headed)
        else:
            from .demo import run_demo

            result = run_demo(headed=args.headed, out=args.out)
        print(f"Completed {result['recipe']}. Report: {result['report']}")
        for artifact in result.get("artifacts", []):
            print(f"Saved {artifact}")
        return 0
    except (RecipeError, FileNotFoundError, PlaywrightError, RuntimeError, ValueError) as exc:
        print(f"browser-pilot: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
