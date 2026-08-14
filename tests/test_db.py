"""Database discovery, read-only access, and the schema guard."""

from __future__ import annotations

import sqlite3
from datetime import datetime

import pytest

from calctl.db import CalctlError, connect, find_database
from calctl.model import to_wallclock
from calctl.query import check_schema, fetch_rows


class TestFindDatabase:
    def test_an_explicit_path_is_used(self, builder):
        assert find_database(builder.path) == builder.path

    def test_a_missing_explicit_path_is_reported_not_replaced(self, tmp_path):
        """A typo must say so rather than silently reading a different database."""
        with pytest.raises(CalctlError, match="does not exist"):
            find_database(tmp_path / "typo.sqlitedb")

    def test_a_directory_is_rejected(self, tmp_path):
        with pytest.raises(CalctlError, match="not a file"):
            find_database(tmp_path)


class TestConnect:
    def test_the_connection_is_read_only(self, builder):
        connection = connect(builder.path)
        try:
            with pytest.raises(sqlite3.OperationalError):
                connection.execute("DELETE FROM CalendarItem")
        finally:
            connection.close()

    def test_rows_are_addressable_by_name(self, builder):
        builder.add_event("Review", datetime(2026, 3, 10, 10, 0))
        connection = connect(builder.path)
        try:
            assert fetch_rows(connection)[0]["title"] == "Review"
        finally:
            connection.close()


class TestSchemaGuard:
    def test_an_intact_schema_passes(self, builder):
        connection = connect(builder.path)
        try:
            check_schema(connection)
        finally:
            connection.close()

    def test_a_missing_column_is_named(self, builder):
        """A schema change must be loud. A silently empty result would read as
        "no meetings today", which is the worst possible way to report this."""
        builder.connection.executescript(
            """
            ALTER TABLE CalendarItem RENAME TO CalendarItemOld;
            CREATE TABLE CalendarItem (ROWID INTEGER PRIMARY KEY, summary TEXT);
            """
        )
        builder.connection.commit()

        connection = connect(builder.path)
        try:
            with pytest.raises(CalctlError, match="CalendarItem.start_date"):
                check_schema(connection)
        finally:
            connection.close()

    def test_a_missing_table_is_named(self, builder):
        builder.connection.execute("DROP TABLE Recurrence")
        builder.connection.commit()
        connection = connect(builder.path)
        try:
            with pytest.raises(CalctlError, match="table Recurrence"):
                check_schema(connection)
        finally:
            connection.close()

    def test_the_guard_runs_before_the_query(self, builder):
        builder.connection.execute("DROP TABLE Identity")
        builder.connection.commit()
        connection = connect(builder.path)
        try:
            with pytest.raises(CalctlError, match="table Identity"):
                fetch_rows(connection)
        finally:
            connection.close()


class TestAppleEpoch:
    def test_timestamps_count_from_2001_not_1970(self):
        """Read as a Unix timestamp, an Apple timestamp lands 31 years early."""
        assert to_wallclock(0, None, all_day=True) == datetime(2001, 1, 1, 0, 0)

    def test_a_known_value_converts(self):
        # 2026-03-10 10:00:00 UTC in Apple-epoch seconds.
        seconds = datetime(2026, 3, 10, 10, 0).timestamp() - 978_307_200
        assert to_wallclock(seconds, "America/New_York", all_day=False) == datetime(
            2026, 3, 10, 10, 0
        )
