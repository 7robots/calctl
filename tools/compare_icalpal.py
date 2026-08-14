"""Diff calctl's output against icalPal's, day by day, over a date range.

The port's correctness bar is "same answer as the tool it replaces", so this is
the check that matters. It needs icalPal installed and reads your real calendar,
which is why it lives here rather than in the test suite.

    uv run python tools/compare_icalpal.py [days_back] [days_forward]
"""

from __future__ import annotations

import collections
import datetime as dt
import json
import shutil
import subprocess
import sys

from calctl.cli import day_bounds
from calctl.db import connect, find_database
from calctl.expand import expand
from calctl.query import fetch_rows


def calctl_days(first: dt.date, last: dt.date) -> dict[dt.date, set[tuple]]:
    connection = connect(find_database(None))
    try:
        rows = fetch_rows(connection)
    finally:
        connection.close()

    start, end = day_bounds(first, last)
    found = collections.defaultdict(set)
    for occurrence in expand(rows, start, end):
        found[occurrence.start.date()].add(
            (occurrence.title, occurrence.start.strftime("%H:%M"))
        )
    return found


def icalpal_days(first: dt.date, last: dt.date, binary: str) -> dict[dt.date, set[tuple]]:
    result = subprocess.run(
        [binary, "events", "--from", first.isoformat(), "--to", last.isoformat(), "-o", "json"],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise SystemExit(f"icalPal failed: {result.stderr.strip()[:200]}")

    found = collections.defaultdict(set)
    for event in json.loads(result.stdout):
        start = dt.datetime.fromisoformat(event["sctime"])
        found[start.date()].add((str(event["title"]), start.strftime("%H:%M")))
    return found


def main() -> int:
    binary = shutil.which("icalPal")
    if not binary:
        raise SystemExit("icalPal is not installed; nothing to compare against.")

    back = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    forward = int(sys.argv[2]) if len(sys.argv) > 2 else 60

    today = dt.date.today()
    first, last = today - dt.timedelta(days=back), today + dt.timedelta(days=forward)

    mine = calctl_days(first, last)
    theirs = icalpal_days(first, last, binary)

    only_mine = only_theirs = 0
    days = sorted(d for d in set(mine) | set(theirs) if first <= d <= last)

    for day in days:
        a, b = mine.get(day, set()), theirs.get(day, set())
        missing, extra = b - a, a - b
        if missing or extra:
            print(f"{day}  calctl={len(a):<3} icalPal={len(b)}")
            for title, when in sorted(missing, key=lambda x: x[1]):
                print(f"    only icalPal: {when}  {title[:64]}")
            for title, when in sorted(extra, key=lambda x: x[1]):
                print(f"    only calctl : {when}  {title[:64]}")
        only_theirs += len(missing)
        only_mine += len(extra)

    total_mine = sum(len(v) for v in mine.values())
    total_theirs = sum(len(v) for v in theirs.values())
    print(
        f"\n{first} .. {last}\n"
        f"calctl={total_mine} icalPal={total_theirs}  "
        f"only-icalPal={only_theirs} only-calctl={only_mine}"
    )
    return 0 if not (only_mine or only_theirs) else 1


if __name__ == "__main__":
    sys.exit(main())
