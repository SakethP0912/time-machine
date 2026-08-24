"""
Command-line interface.

    python -m timemachine "Katy, Texas" --birthday 2001-03-14 --year 2011
    python -m timemachine "Leeds, UK" -b 1988-07-02 -y 1996 --theme summer_vacation
    python -m timemachine --serve

Useful for scripting, for testing without a browser, and for generating a batch
of capsules. Writes a standalone HTML file and a JSON file to ./output/.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import webbrowser
from pathlib import Path

from pydantic import ValidationError as PydanticValidationError

from .agent import generate_capsule
from .config import settings
from .errors import TimeMachineError
from .logging_setup import setup_logging
from .models import CapsuleRequest
from .render.capsule import render_capsule_html

# ANSI colours, disabled automatically when output isn't a terminal.
_TTY = sys.stdout.isatty()
DIM = "\033[2m" if _TTY else ""
ORANGE = "\033[38;5;209m" if _TTY else ""
BOLD = "\033[1m" if _TTY else ""
RESET = "\033[0m" if _TTY else ""


def build_parser() -> argparse.ArgumentParser:
    """Define the CLI surface."""
    parser = argparse.ArgumentParser(
        prog="timemachine",
        description="Reconstruct what a specific year, place, and age actually felt like.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "examples:\n"
            "  python -m timemachine \"Katy, Texas\" -b 2001-03-14 -y 2011\n"
            "  python -m timemachine \"Katy, Texas\" -b 2001-03-14 -y 2011 -d 2011-06-11\n"
            "  python -m timemachine \"Portland, Maine\" -b 1985-11-30 -y 1996 -t summer_vacation\n"
            "  python -m timemachine --serve\n"
        ),
    )
    parser.add_argument("location", nargs="?", help="Where you were, e.g. 'Katy, Texas'")
    parser.add_argument("-b", "--birthday", help="Your date of birth, YYYY-MM-DD")
    parser.add_argument("-y", "--year", type=int, help="The year to travel back to")
    parser.add_argument(
        "-t",
        "--theme",
        default="saturday_morning",
        choices=[
            "saturday_morning", "summer_vacation", "middle_school",
            "school_night", "holiday_break", "birthday", "custom",
        ],
        help="Which slice of the year to reconstruct (default: saturday_morning)",
    )
    parser.add_argument("--custom-theme", default="", help="Free-text theme, with --theme custom")
    parser.add_argument("-m", "--memory", default="", help="A specific memory to build around")
    parser.add_argument(
        "-d",
        "--date",
        default="",
        help="Pin an exact day, YYYY-MM-DD. Omit to let the theme choose a plausible one.",
    )
    parser.add_argument("-o", "--output", type=Path, help="Where to write the HTML file")
    parser.add_argument("--open", action="store_true", help="Open the capsule in your browser")
    parser.add_argument("--json", action="store_true", help="Print the capsule as JSON to stdout")
    parser.add_argument("--serve", action="store_true", help="Start the web interface instead")
    parser.add_argument("--clear-cache", action="store_true", help="Delete cached API responses")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the CLI. Returns a process exit code."""
    args = build_parser().parse_args(argv)
    setup_logging()

    if args.serve:
        from .server.app import main as serve

        serve()
        return 0

    if args.clear_cache:
        from .cache import cache

        print(f"Cleared {cache.clear()} cached responses.")
        if not args.location:
            return 0

    # --- validate arguments ------------------------------------------------
    missing = [
        name
        for name, value in (("location", args.location), ("--birthday", args.birthday), ("--year", args.year))
        if not value
    ]
    if missing:
        print(f"error: missing required argument(s): {', '.join(missing)}", file=sys.stderr)
        print("run with --help for usage, or --serve for the web interface", file=sys.stderr)
        return 2

    try:
        birthday = dt.date.fromisoformat(args.birthday)
    except ValueError:
        print(f"error: --birthday must be YYYY-MM-DD, got {args.birthday!r}", file=sys.stderr)
        return 2

    exact_date = None
    if args.date:
        try:
            exact_date = dt.date.fromisoformat(args.date)
        except ValueError:
            print(f"error: --date must be YYYY-MM-DD, got {args.date!r}", file=sys.stderr)
            return 2

    try:
        request = CapsuleRequest(
            location=args.location,
            birthday=birthday,
            year=args.year,
            theme=args.theme,
            custom_theme=args.custom_theme,
            memory=args.memory,
            exact_date=exact_date,
        )
    except PydanticValidationError as exc:
        message = exc.errors()[0].get("msg", "invalid input").replace("Value error, ", "")
        print(f"error: {message}", file=sys.stderr)
        return 2

    if not settings.has_anthropic_key:
        print(
            "error: ANTHROPIC_API_KEY is not set.\n"
            "  Get a key at https://console.anthropic.com/settings/keys\n"
            "  then: cp .env.example .env  and paste it in.",
            file=sys.stderr,
        )
        return 1

    # --- run ---------------------------------------------------------------
    print(f"\n{BOLD}Winding the clock back to {request.year}...{RESET}\n")

    def on_event(event) -> None:
        """Print progress as it happens. Skips the noisy event kinds."""
        if event.kind in ("tool_result", "thinking"):
            return
        marker = f"{ORANGE}>{RESET}" if event.kind != "error" else "!"
        print(f"  {marker} {event.message}")

    try:
        capsule, usage = generate_capsule(request, on_event)
    except TimeMachineError as exc:
        print(f"\nerror: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\ncancelled", file=sys.stderr)
        return 130

    # --- write output ------------------------------------------------------
    settings.output_dir.mkdir(parents=True, exist_ok=True)
    slug = f"{request.location.split(',')[0].strip().lower().replace(' ', '-')}-{request.year}"
    html_path = args.output or settings.output_dir / f"{slug}.html"
    json_path = html_path.with_suffix(".json")

    html_path.write_text(render_capsule_html(capsule), encoding="utf-8")
    json_path.write_text(json.dumps(capsule.model_dump(), indent=2), encoding="utf-8")

    if args.json:
        print(json.dumps(capsule.model_dump(), indent=2))

    print(f"\n{BOLD}{capsule.headline}{RESET}")
    print(f"{DIM}  {len(capsule.citations)} sources · {len(capsule.gaps)} noted gaps · "
          f"{usage['tool_calls']} tool calls · "
          f"{usage['input_tokens']:,} in / {usage['output_tokens']:,} out tokens{RESET}")
    print(f"\n  html  {html_path}")
    print(f"  json  {json_path}\n")

    if args.open:
        webbrowser.open(html_path.resolve().as_uri())

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
