"""Timestamp conversion and the shape of one emitted occurrence."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from .db import APPLE_EPOCH_OFFSET

# EKEventStatus. Canceled events are dropped: Calendar.app keeps the row around
# after an organizer cancels, and showing it would put a meeting that is not
# happening on today's list.
STATUS_CANCELED = 3

# The timezone name Apple uses for dates with no zone of their own -- birthdays
# and all-day events. The stored instant is UTC midnight of the intended day.
FLOATING_TZ = "_float"


def to_wallclock(raw: float | int, tz_name: str | None, all_day: bool) -> datetime:
    """Convert an Apple timestamp to the naive wall-clock time to display.

    Returns a naive datetime deliberately. Recurrence expansion happens in
    wall-clock terms (see `recurrence.build_rule`), and the zone the result
    belongs to is a property of the event, not of the number -- `display_zone()`
    answers that.
    """
    seconds = raw + APPLE_EPOCH_OFFSET

    if all_day:
        # Stored as UTC midnight of the intended day; read it back in UTC and the
        # date is right regardless of where the reader is.
        return datetime.fromtimestamp(seconds, tz=timezone.utc).replace(tzinfo=None)

    if tz_name == FLOATING_TZ:
        # A floating time means "this clock time, wherever you are", but it is
        # stored as though the clock time were UTC. Undo the local offset so the
        # wall clock reads as intended.
        offset = datetime.fromtimestamp(seconds).astimezone().utcoffset()
        seconds -= offset.total_seconds() if offset else 0

    return datetime.fromtimestamp(seconds).replace(tzinfo=None)


def display_zone(all_day: bool):
    """The timezone a wall-clock value should be stamped with for output.

    All-day events are reported in UTC, matching how they are stored: midnight
    UTC on the day in question. Everything else is reported in local time, which
    is the zone the user is reading the list in.
    """
    if all_day:
        return timezone.utc
    return datetime.now().astimezone().tzinfo


def localize(naive: datetime, all_day: bool) -> datetime:
    """Stamp a naive wall-clock datetime with the zone it should be reported in.

    Done per occurrence rather than once for the series, so an occurrence on the
    far side of a daylight-saving change gets that side's offset.
    """
    if all_day:
        return naive.replace(tzinfo=timezone.utc)
    return naive.astimezone()


def parse_json_array(value: str | None) -> list:
    """Read one of the query's `json_group_array` columns.

    SQLite emits `[null]` for a group with no matching rows, so nulls are
    stripped rather than passed through as None entries.
    """
    if not value:
        return []
    try:
        items = json.loads(value)
    except (json.JSONDecodeError, TypeError):
        return []
    if not isinstance(items, list):
        return []
    return [i for i in items if i is not None]


@dataclass
class Occurrence:
    """One event on one day, ready to be printed."""

    uuid: str
    rowid: int
    title: str
    start: datetime
    end: datetime
    calendar: str = ""
    account: str = ""
    location: str = ""
    address: str = ""
    notes: str = ""
    url: str = ""
    conference_url: str = ""
    attendees: list[str] = field(default_factory=list)
    all_day: bool = False
    has_recurrences: bool = False
    status: int = 0
    availability: int = 0
    daynum: int | None = None

    @property
    def duration(self) -> timedelta:
        return self.end - self.start

    def to_dict(self) -> dict:
        """Serialize with the key names Librarian and icalPal consumers expect.

        `sctime`/`ectime` are the fields to trust and the ones consumers read:
        they carry *this occurrence* with a UTC offset, where `start_date` holds
        the series' original start.
        """
        return {
            "UUID": self.uuid,
            "ROWID": self.rowid,
            "title": self.title,
            "calendar": self.calendar,
            "account": self.account,
            "store": self.account,
            "sctime": _format(self.start),
            "ectime": _format(self.end),
            "sseconds": int(self.start.timestamp()),
            "eseconds": int(self.end.timestamp()),
            "start_date": int(self.start.timestamp()) - APPLE_EPOCH_OFFSET,
            "end_date": int(self.end.timestamp()) - APPLE_EPOCH_OFFSET,
            "duration": int(self.duration.total_seconds()),
            "all_day": int(self.all_day),
            "has_recurrences": int(self.has_recurrences),
            "status": self.status,
            "availability": self.availability,
            "location": self.location,
            "address": self.address,
            "notes": self.notes,
            "url": self.url,
            "conference_url_detected": self.conference_url,
            "attendees": self.attendees,
            "daynum": self.daynum,
        }


def _format(value: datetime) -> str:
    """Format as `2026-08-14 10:00:00 -0400`, which is what consumers parse."""
    return value.strftime("%Y-%m-%d %H:%M:%S %z")
