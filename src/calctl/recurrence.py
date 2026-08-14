"""Turning Apple's recurrence rows into RFC 5545 recurrence rules.

Apple stores repetition in two pieces: numeric `frequency`/`interval`/`count` on
the `Recurrence` row, and a proprietary `specifier` string for the rest. The
specifier maps almost directly onto RFC 5545, which lets `dateutil.rrule` do the
expansion instead of walking dates by hand:

    D=MO,WE   ->  BYDAY=MO,WE          D=+1TH  ->  BYDAY=+1TH
    M=1,15    ->  BYMONTHDAY=1,15      O=3     ->  BYMONTH=3
    S=-1      ->  BYSETPOS=-1

A leading `0` on a day token (`D=0TH`) means "every Thursday" -- the zero is an
absent ordinal, not the zeroth week.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from dateutil.rrule import DAILY, FR, MO, MONTHLY, SA, SU, TH, TU, WE, WEEKLY, YEARLY, rrule

# Apple's `frequency` is 1-based over (daily, weekly, monthly, yearly).
FREQUENCIES = {1: DAILY, 2: WEEKLY, 3: MONTHLY, 4: YEARLY}

# Apple's two-letter day codes, and its own day-of-week numbering (`week_start`),
# which starts at Sunday. `7` means unset.
WEEKDAYS = {"SU": SU, "MO": MO, "TU": TU, "WE": WE, "TH": TH, "FR": FR, "SA": SA}
WEEK_START = {0: SU, 1: MO, 2: TU, 3: WE, 4: TH, 5: FR, 6: SA}


@dataclass
class Specifier:
    """A parsed `Recurrence.specifier` string."""

    weekdays: list[str] = field(default_factory=list)  # raw tokens, e.g. "+1TH"
    monthdays: list[int] = field(default_factory=list)
    months: list[int] = field(default_factory=list)
    setpos: int | None = None
    unknown: list[str] = field(default_factory=list)


def parse_specifier(specifier: str | None) -> Specifier:
    """Parse a specifier string. Unrecognized keys are collected, not fatal.

    An unknown key means Apple added something; dropping the whole rule over it
    would hide the event entirely, so the rest of the rule is still applied.
    """
    parsed = Specifier()
    if not specifier:
        return parsed

    for clause in specifier.split(";"):
        if "=" not in clause:
            if clause:
                parsed.unknown.append(clause)
            continue

        key, _, value = clause.partition("=")
        if key == "D":
            parsed.weekdays = [v for v in value.split(",") if v]
        elif key == "M":
            parsed.monthdays = [int(v) for v in value.split(",") if _is_int(v)]
        elif key == "O":
            parsed.months = [int(v) for v in value.split(",") if _is_int(v)]
        elif key == "S":
            parsed.setpos = int(value) if _is_int(value) else None
        else:
            parsed.unknown.append(clause)

    return parsed


def _is_int(value: str) -> bool:
    try:
        int(value)
    except ValueError:
        return False
    return True


def _weekday(token: str):
    """Convert a day token such as `0TH`, `+3TH` or `-1FR` to a dateutil weekday.

    Returns None for a token naming a day we do not recognize.
    """
    code = token[-2:].upper()
    day = WEEKDAYS.get(code)
    if day is None:
        return None

    ordinal_text = token[:-2]
    if ordinal_text in ("", "0", "+0", "-0"):
        return day
    try:
        ordinal = int(ordinal_text)
    except ValueError:
        return day
    return day(ordinal) if ordinal else day


def build_rule(
    dtstart: datetime,
    frequency: int | None,
    interval: int | None,
    specifier: str | None = None,
    count: int | None = None,
    until: datetime | None = None,
    week_start: int | None = None,
) -> rrule | None:
    """Build an rrule for one series, or None if the row does not describe one.

    `dtstart` and `until` must be naive wall-clock datetimes. Expansion happens
    in wall-clock terms on purpose: a 10:00 meeting stays at 10:00 across a
    daylight-saving change, which is how calendars behave and what expanding in
    absolute time would get wrong.
    """
    freq = FREQUENCIES.get(frequency or 0)
    if freq is None:
        return None

    parsed = parse_specifier(specifier)

    byweekday = [wd for wd in (_weekday(t) for t in parsed.weekdays) if wd is not None]

    kwargs: dict = {
        "dtstart": dtstart,
        "interval": max(1, interval or 1),
    }
    if byweekday:
        kwargs["byweekday"] = byweekday
    if parsed.monthdays:
        kwargs["bymonthday"] = parsed.monthdays
    if parsed.months:
        kwargs["bymonth"] = parsed.months
    if parsed.setpos is not None:
        kwargs["bysetpos"] = parsed.setpos
    if count and count > 0:
        kwargs["count"] = count
    if until is not None:
        kwargs["until"] = until
    if week_start is not None and week_start in WEEK_START:
        kwargs["wkst"] = WEEK_START[week_start]

    return rrule(freq, **kwargs)
