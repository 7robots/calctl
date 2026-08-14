"""Turning calendar rows into the occurrences that fall inside a window.

Three things make this more than a date filter, and each is a place icalPal
earned its bugs:

* **Multi-day events** are reported once per day they cover, each day clipped to
  23:59:59.
* **Detached occurrences** -- a single instance of a series that was moved or
  edited -- exist as their own rows, so the series must not also emit the
  occurrence it replaced.
* **Exception dates** are the days deleted from a series, removed after expansion.
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from .model import (
    STATUS_CANCELED,
    Occurrence,
    localize,
    parse_json_array,
    to_wallclock,
)
from .recurrence import build_rule

# icalPal's guard against a corrupt duration turning into an unbounded loop.
MAX_EVENT_DAYS = 100_000

SECONDS_PER_DAY = 86_400


def in_window(
    start: datetime,
    end: datetime,
    window_start: datetime,
    window_end: datetime,
    all_day: bool = False,
) -> bool:
    """Whether an event overlaps the window.

    A timed event counts as inside if it starts before the window ends and has
    not already finished when the window opens, so a meeting running across
    midnight shows up on both days.

    An all-day event is compared by *date* instead. It is stamped UTC while the
    window is local, so comparing instants makes a day-long event overlap two
    local days -- which is how "tomorrow's birthday" ends up on today's list.
    An all-day event belongs to the days it names, whatever the reader's offset.
    """
    if all_day:
        return start.date() <= window_end.date() and end.date() >= window_start.date()
    return start < window_end and max(start, end) >= window_start


def expand(
    rows: list[sqlite3.Row],
    window_start: datetime,
    window_end: datetime,
) -> list[Occurrence]:
    """Expand every row into the occurrences that fall inside the window.

    Args:
        rows: Every row from the event query.
        window_start: First instant to include (timezone-aware).
        window_end: Last instant to include (timezone-aware).

    Returns:
        Occurrences sorted by start time.
    """
    detached = _detached_timestamps(rows)

    occurrences: list[Occurrence] = []
    for row in rows:
        if row["status"] == STATUS_CANCELED:
            continue
        occurrences.extend(_expand_row(row, window_start, window_end, detached))

    occurrences.sort(key=lambda o: (o.start, o.title or ""))
    return occurrences


def _detached_timestamps(rows: list[sqlite3.Row]) -> dict[int, list[float]]:
    """Map each series to the slots whose occurrence lives in its own row.

    Those slots must be suppressed when the series expands, or a moved meeting
    would appear twice -- once where it was, once where it is.

    Raw timestamps are returned rather than dates because turning one into a date
    needs the series' own frame: an all-day event is read in UTC and a timed one
    in local time, and for a late-evening event those disagree about the day.
    """
    detached: dict[int, list[float]] = defaultdict(list)
    for row in rows:
        master = row["orig_item_id"]
        if not master or row["orig_date"] is None:
            continue
        # orig_date records the slot in the series being replaced.
        detached[master].append(row["orig_date"])
    return detached


def _expand_row(
    row: sqlite3.Row,
    window_start: datetime,
    window_end: datetime,
    detached: dict[int, list[float]],
) -> list[Occurrence]:
    """Expand one row into its in-window occurrences."""
    if row["start_date"] is None or row["end_date"] is None:
        return []

    all_day = bool(row["all_day"])
    start = to_wallclock(row["start_date"], row["start_tz"], all_day)
    end = to_wallclock(row["end_date"], row["end_tz"], all_day)
    if end < start:
        end = start

    if row["has_recurrences"] and row["frequency"]:
        return _expand_recurring(row, start, end, window_start, window_end, detached, all_day)
    return _expand_single(row, start, end, window_start, window_end, all_day)


def _expand_single(
    row: sqlite3.Row,
    start: datetime,
    end: datetime,
    window_start: datetime,
    window_end: datetime,
    all_day: bool,
) -> list[Occurrence]:
    """Expand a non-recurring event, one occurrence per day it covers."""
    span_days = int((end - start).total_seconds()) // SECONDS_PER_DAY
    if span_days > MAX_EVENT_DAYS:
        return []

    day_start, day_end = start, end
    if span_days > 0:
        # Each day of a multi-day event ends at 23:59:59 of that day.
        day_end = day_start.replace(hour=23, minute=59, second=59, microsecond=0)

    found = []
    for index in range(span_days + 1):
        aware_start, aware_end = localize(day_start, all_day), localize(day_end, all_day)
        if _past_window(aware_start, window_end, all_day):
            break
        if in_window(aware_start, aware_end, window_start, window_end, all_day):
            found.append(
                _build(
                    row,
                    aware_start,
                    aware_end,
                    all_day,
                    daynum=index + 1 if span_days else None,
                )
            )
        day_start += timedelta(days=1)
        day_end += timedelta(days=1)

    return found


def _expand_recurring(
    row: sqlite3.Row,
    start: datetime,
    end: datetime,
    window_start: datetime,
    window_end: datetime,
    detached: dict[int, list[float]],
    all_day: bool,
) -> list[Occurrence]:
    """Expand a recurring series across the window."""
    duration = end - start

    until = None
    if row["recurrence_end_date"]:
        until = to_wallclock(row["recurrence_end_date"], None, all_day)

    rule = build_rule(
        dtstart=start,
        frequency=row["frequency"],
        interval=row["interval"],
        specifier=row["specifier"],
        count=row["count"],
        until=until,
        week_start=row["week_start"],
    )
    if rule is None:
        return _expand_single(row, start, end, window_start, window_end, all_day)

    # rrule works in the same wall-clock frame as `start`, so the window has to
    # be expressed there too. The lower bound reaches back by the event's
    # duration, or a long occurrence that began before the window would be missed.
    if all_day:
        # All-day events are dated, not timed: converting the window into UTC
        # would shift its edges off midnight and miss the day's own occurrence.
        lower = datetime.combine(window_start.date(), datetime.min.time())
        upper = datetime.combine(window_end.date(), datetime.max.time())
    else:
        lower = _to_frame(window_start)
        upper = _to_frame(window_end)
    lower -= max(duration, timedelta(0))

    # Both sets are read in the series' own frame, so they line up with the dates
    # the expansion produces.
    skip_dates = {
        to_wallclock(value, None, all_day).date()
        for value in detached.get(row["rowid"], [])
    }
    exceptions = {
        to_wallclock(value, None, all_day).date()
        for value in parse_json_array(row["exception_dates"])
    }

    found = []
    seen: set[datetime] = set()
    for occurrence_start in rule.between(lower, upper, inc=True):
        if occurrence_start in seen:
            continue
        seen.add(occurrence_start)

        occurrence_date = occurrence_start.date()
        if occurrence_date in skip_dates or occurrence_date in exceptions:
            continue

        aware_start = localize(occurrence_start, all_day)
        aware_end = localize(occurrence_start + duration, all_day)
        if in_window(aware_start, aware_end, window_start, window_end, all_day):
            found.append(_build(row, aware_start, aware_end, all_day))

    return found


def _past_window(start: datetime, window_end: datetime, all_day: bool) -> bool:
    """Whether a multi-day walk has gone past the window and can stop."""
    if all_day:
        return start.date() > window_end.date()
    return start > window_end


def _to_frame(value: datetime) -> datetime:
    """Express an aware datetime as a naive local wall-clock value."""
    return value.astimezone().replace(tzinfo=None)


def _build(
    row: sqlite3.Row,
    start: datetime,
    end: datetime,
    all_day: bool,
    daynum: int | None = None,
) -> Occurrence:
    """Assemble an Occurrence from a row and a resolved start/end."""
    return Occurrence(
        uuid=row["uuid"] or "",
        rowid=row["rowid"],
        title=row["title"] or "",
        start=start,
        end=end,
        calendar=row["calendar"] or "",
        account=row["account"] or "",
        location=row["location"] or "",
        address=row["address"] or "",
        notes=row["notes"] or "",
        url=row["url"] or "",
        conference_url=row["conference_url"] or "",
        attendees=[str(a) for a in parse_json_array(row["attendees"])],
        all_day=all_day,
        has_recurrences=bool(row["has_recurrences"]),
        status=row["status"] or 0,
        availability=row["availability"] or 0,
        daynum=daynum,
    )
