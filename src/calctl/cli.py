"""Command-line interface.

The command names mirror icalPal's, because calctl is meant to be a drop-in
replacement for the one call Librarian makes: `eventsToday -o json`.
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import date, datetime, timedelta

from . import __version__
from .db import CalctlError, connect, find_database
from .expand import expand
from .output import FORMATTERS
from .query import fetch_rows

# `eventsToday+3` -- today plus the next two days.
TODAY_PLUS = re.compile(r"^eventsToday\+(\d+)$")

RELATIVE_DAYS = re.compile(r"^([+-])(\d+)$")


def parse_date(value: str) -> date:
    """Parse a date argument.

    Accepts `today`, `tomorrow`, `yesterday`, `+N`, `-N`, and `YYYY-MM-DD`.
    """
    today = date.today()
    lowered = value.strip().lower()

    if lowered == "today":
        return today
    if lowered == "tomorrow":
        return today + timedelta(days=1)
    if lowered == "yesterday":
        return today - timedelta(days=1)

    relative = RELATIVE_DAYS.match(lowered)
    if relative:
        offset = int(relative.group(2))
        return today + timedelta(days=offset if relative.group(1) == "+" else -offset)

    try:
        return date.fromisoformat(lowered)
    except ValueError as exc:
        raise CalctlError(
            f"Could not read date {value!r}. Use YYYY-MM-DD, today, tomorrow, "
            "yesterday, +N or -N."
        ) from exc


def day_bounds(first: date, last: date) -> tuple[datetime, datetime]:
    """Return the local instants spanning `first` 00:00:00 to `last` 23:59:59."""
    start = datetime(first.year, first.month, first.day).astimezone()
    end = datetime(last.year, last.month, last.day, 23, 59, 59).astimezone()
    return start, end


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="calctl",
        description="Read macOS Calendar events from the command line.",
    )
    parser.add_argument(
        "command",
        help="eventsToday, eventsToday+N, or events (with --from/--to)",
    )
    parser.add_argument(
        "-o", "--output", default="text", choices=sorted(FORMATTERS),
        help="output format (default: text)",
    )
    parser.add_argument("--from", dest="from_date", help="first day to include")
    parser.add_argument("--to", dest="to_date", help="last day to include")
    parser.add_argument(
        "--days", type=int, help="number of days to include, starting at --from"
    )
    parser.add_argument(
        "--calendar", action="append", default=[], metavar="NAME",
        help="only this calendar (repeatable)",
    )
    parser.add_argument(
        "--exclude-calendar", action="append", default=[], metavar="NAME",
        help="skip this calendar (repeatable)",
    )
    parser.add_argument("--db", help="path to Calendar.sqlitedb")
    parser.add_argument("-V", "--version", action="version", version=f"calctl {__version__}")
    return parser


def resolve_window(args: argparse.Namespace) -> tuple[datetime, datetime]:
    """Work out the window to report on from the command and date options."""
    today = date.today()

    if args.command == "eventsToday":
        return day_bounds(today, today)

    plus = TODAY_PLUS.match(args.command)
    if plus:
        # `eventsToday+1` is today alone, matching icalPal: the count includes
        # the start day.
        span = max(1, int(plus.group(1)))
        return day_bounds(today, today + timedelta(days=span - 1))

    if args.command != "events":
        raise CalctlError(
            f"Unknown command {args.command!r}. "
            "Use eventsToday, eventsToday+N, or events."
        )

    first = parse_date(args.from_date) if args.from_date else today
    if args.days is not None:
        if args.days < 1:
            raise CalctlError("--days must be at least 1")
        last = first + timedelta(days=args.days - 1)
    elif args.to_date:
        last = parse_date(args.to_date)
    else:
        last = first

    if last < first:
        raise CalctlError("--from must not be after --to")

    return day_bounds(first, last)


def run(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    window_start, window_end = resolve_window(args)

    database = find_database(args.db)
    connection = connect(database)
    try:
        rows = fetch_rows(connection)
    finally:
        connection.close()

    occurrences = expand(rows, window_start, window_end)

    if args.calendar:
        wanted = set(args.calendar)
        occurrences = [o for o in occurrences if o.calendar in wanted]
    if args.exclude_calendar:
        unwanted = set(args.exclude_calendar)
        occurrences = [o for o in occurrences if o.calendar not in unwanted]

    print(FORMATTERS[args.output](occurrences))
    return 0


def main(argv: list[str] | None = None) -> int:
    """Entry point. Errors become a message and a non-zero exit, never a traceback."""
    try:
        return run(argv)
    except CalctlError as exc:
        print(f"calctl: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
