"""A synthetic Calendar database.

Tests build their own database rather than reading the real one, so they run on
any machine, need no Full Disk Access, and can assert on events that would
otherwise be whatever happens to be on someone's calendar.

The timezone is pinned too: `to_wallclock` and the window bounds are local-time
dependent, so an unpinned zone would make results vary by machine.
"""

from __future__ import annotations

import os
import sqlite3
import time
from datetime import datetime, timedelta, timezone

import pytest

from calctl.db import APPLE_EPOCH_OFFSET

TEST_TZ = "America/New_York"

SCHEMA = """
CREATE TABLE Store (
    ROWID INTEGER PRIMARY KEY, name TEXT, type INTEGER, disabled INTEGER
);
CREATE TABLE Calendar (
    ROWID INTEGER PRIMARY KEY, store_id INTEGER, title TEXT, subcal_url TEXT
);
CREATE TABLE CalendarItem (
    ROWID INTEGER PRIMARY KEY,
    UUID TEXT, summary TEXT, description TEXT, url TEXT,
    conference_url_detected TEXT, all_day INTEGER, status INTEGER,
    availability INTEGER, invitation_status INTEGER, has_recurrences INTEGER,
    orig_item_id INTEGER, orig_date REAL, start_date REAL, end_date REAL,
    start_tz TEXT, end_tz TEXT, calendar_id INTEGER, location_id INTEGER
);
CREATE TABLE Location (
    ROWID INTEGER PRIMARY KEY, title TEXT, address TEXT
);
CREATE TABLE Recurrence (
    ROWID INTEGER PRIMARY KEY, owner_id INTEGER, frequency INTEGER,
    interval INTEGER, count INTEGER, week_start INTEGER, specifier TEXT,
    end_date REAL
);
CREATE TABLE ExceptionDate (owner_id INTEGER, date REAL);
CREATE TABLE Participant (owner_id INTEGER, identity_id INTEGER);
CREATE TABLE Identity (ROWID INTEGER PRIMARY KEY, display_name TEXT);
"""


@pytest.fixture(autouse=True)
def fixed_timezone():
    """Pin the local timezone for the duration of a test."""
    original = os.environ.get("TZ")
    os.environ["TZ"] = TEST_TZ
    time.tzset()
    yield
    if original is None:
        del os.environ["TZ"]
    else:
        os.environ["TZ"] = original
    time.tzset()


def apple_time(value: datetime) -> float:
    """Convert a datetime to the Apple-epoch seconds the database stores.

    A naive value is read as local time, which is how the database stores events
    that carry a real timezone.
    """
    if value.tzinfo is None:
        value = value.astimezone()
    return value.timestamp() - APPLE_EPOCH_OFFSET


def utc_apple_time(value: datetime) -> float:
    """Apple-epoch seconds for a wall-clock value stored as UTC.

    This is how all-day and floating events are stored: the intended wall clock,
    pinned to UTC.
    """
    return value.replace(tzinfo=timezone.utc).timestamp() - APPLE_EPOCH_OFFSET


class CalendarBuilder:
    """Builds a synthetic Calendar database one event at a time."""

    def __init__(self, path):
        self.path = path
        self.connection = sqlite3.connect(path)
        self.connection.executescript(SCHEMA)
        self._next_rowid = 1
        self._next_identity = 1
        self.add_store(1, "Test Account")
        self.add_calendar(1, 1, "Work")

    def add_store(self, rowid: int, name: str, disabled: int = 0, type_: int = 1) -> None:
        self.connection.execute(
            "INSERT INTO Store (ROWID, name, type, disabled) VALUES (?, ?, ?, ?)",
            (rowid, name, type_, disabled),
        )

    def add_calendar(self, rowid: int, store_id: int, title: str) -> None:
        self.connection.execute(
            "INSERT INTO Calendar (ROWID, store_id, title, subcal_url) VALUES (?, ?, ?, NULL)",
            (rowid, store_id, title),
        )

    def add_event(
        self,
        title: str,
        start: datetime,
        end: datetime | None = None,
        *,
        duration: timedelta = timedelta(hours=1),
        calendar_id: int = 1,
        all_day: bool = False,
        floating: bool = False,
        status: int = 0,
        uuid: str | None = None,
        tz: str | None = TEST_TZ,
        # Recurrence
        frequency: int | None = None,
        interval: int = 1,
        count: int = 0,
        specifier: str | None = None,
        recurrence_end: datetime | None = None,
        week_start: int = 7,
        exceptions: list[datetime] | None = None,
        # Detached occurrence
        orig_item_id: int = 0,
        orig_date: datetime | None = None,
        location: str | None = None,
        attendees: list[str] | None = None,
        notes: str | None = None,
    ) -> int:
        """Insert one event and return its rowid."""
        rowid = self._next_rowid
        self._next_rowid += 1

        stamp = utc_apple_time if (all_day or floating) else apple_time
        end = end if end is not None else start + duration
        tz_name = "_float" if (all_day or floating) else tz

        location_id = None
        if location is not None:
            location_id = rowid
            self.connection.execute(
                "INSERT INTO Location (ROWID, title, address) VALUES (?, ?, NULL)",
                (location_id, location),
            )

        self.connection.execute(
            """INSERT INTO CalendarItem (
                   ROWID, UUID, summary, description, url, conference_url_detected,
                   all_day, status, availability, invitation_status, has_recurrences,
                   orig_item_id, orig_date, start_date, end_date, start_tz, end_tz,
                   calendar_id, location_id
               ) VALUES (?, ?, ?, ?, NULL, NULL, ?, ?, 0, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                rowid,
                uuid or f"uuid-{rowid}",
                title,
                notes,
                int(all_day),
                status,
                int(frequency is not None),
                orig_item_id,
                apple_time(orig_date) if orig_date else None,
                stamp(start),
                stamp(end),
                tz_name,
                tz_name,
                calendar_id,
                location_id,
            ),
        )

        if frequency is not None:
            self.connection.execute(
                """INSERT INTO Recurrence (
                       ROWID, owner_id, frequency, interval, count, week_start,
                       specifier, end_date
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    rowid,
                    rowid,
                    frequency,
                    interval,
                    count,
                    week_start,
                    specifier,
                    # Framed like the event itself, which is how Calendar stores
                    # it: an all-day series' end date is pinned to UTC too.
                    stamp(recurrence_end) if recurrence_end else None,
                ),
            )

        for exception in exceptions or []:
            self.connection.execute(
                "INSERT INTO ExceptionDate (owner_id, date) VALUES (?, ?)",
                (rowid, stamp(exception)),
            )

        for name in attendees or []:
            identity = self._next_identity
            self._next_identity += 1
            self.connection.execute(
                "INSERT INTO Identity (ROWID, display_name) VALUES (?, ?)",
                (identity, name),
            )
            self.connection.execute(
                "INSERT INTO Participant (owner_id, identity_id) VALUES (?, ?)",
                (rowid, identity),
            )

        self.connection.commit()
        return rowid


@pytest.fixture
def builder(tmp_path):
    """A CalendarBuilder writing to a temporary database."""
    database = CalendarBuilder(tmp_path / "Calendar.sqlitedb")
    yield database
    database.connection.close()
