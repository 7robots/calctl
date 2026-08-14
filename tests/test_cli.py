"""Command parsing, window resolution, and error reporting."""

from __future__ import annotations

import argparse
import json
from datetime import date, datetime, timedelta

import pytest

from calctl.cli import build_parser, main, parse_date, resolve_window
from calctl.db import CalctlError


def window_for(command: str, **options):
    args = argparse.Namespace(
        command=command,
        from_date=options.get("from_date"),
        to_date=options.get("to_date"),
        days=options.get("days"),
    )
    return resolve_window(args)


class TestParseDate:
    def test_an_iso_date(self):
        assert parse_date("2026-03-10") == date(2026, 3, 10)

    def test_today(self):
        assert parse_date("today") == date.today()

    def test_tomorrow(self):
        assert parse_date("tomorrow") == date.today() + timedelta(days=1)

    def test_yesterday(self):
        assert parse_date("yesterday") == date.today() - timedelta(days=1)

    def test_a_positive_offset(self):
        assert parse_date("+3") == date.today() + timedelta(days=3)

    def test_a_negative_offset(self):
        assert parse_date("-3") == date.today() - timedelta(days=3)

    def test_case_is_ignored(self):
        assert parse_date("Today") == date.today()

    def test_an_unreadable_date_is_reported(self):
        with pytest.raises(CalctlError, match="Could not read date"):
            parse_date("next tuesday")


class TestResolveWindow:
    def test_events_today_covers_one_day(self):
        start, end = window_for("eventsToday")
        assert start.date() == date.today()
        assert end.date() == date.today()
        assert start.strftime("%H:%M:%S") == "00:00:00"
        assert end.strftime("%H:%M:%S") == "23:59:59"

    def test_events_today_plus_one_is_today_alone(self):
        """Matching icalPal: the count includes the start day."""
        assert window_for("eventsToday+1") == window_for("eventsToday")

    def test_events_today_plus_three_covers_three_days(self):
        _, end = window_for("eventsToday+3")
        assert end.date() == date.today() + timedelta(days=2)

    def test_events_defaults_to_today(self):
        start, end = window_for("events")
        assert start.date() == end.date() == date.today()

    def test_a_from_and_to_range(self):
        start, end = window_for("events", from_date="2026-03-10", to_date="2026-03-12")
        assert (start.date(), end.date()) == (date(2026, 3, 10), date(2026, 3, 12))

    def test_days_counts_from_the_start(self):
        start, end = window_for("events", from_date="2026-03-10", days=3)
        assert (start.date(), end.date()) == (date(2026, 3, 10), date(2026, 3, 12))

    def test_days_overrides_to(self):
        _, end = window_for("events", from_date="2026-03-10", to_date="2026-03-31", days=2)
        assert end.date() == date(2026, 3, 11)

    def test_zero_days_is_rejected(self):
        with pytest.raises(CalctlError, match="at least 1"):
            window_for("events", from_date="2026-03-10", days=0)

    def test_a_backwards_range_is_rejected(self):
        with pytest.raises(CalctlError, match="must not be after"):
            window_for("events", from_date="2026-03-12", to_date="2026-03-10")

    def test_an_unknown_command_is_rejected(self):
        with pytest.raises(CalctlError, match="Unknown command"):
            window_for("eventsWhenever")


class TestParser:
    def test_json_and_text_are_the_formats(self):
        assert build_parser().parse_args(["eventsToday", "-o", "json"]).output == "json"

    def test_text_is_the_default(self):
        assert build_parser().parse_args(["eventsToday"]).output == "text"

    def test_an_unknown_format_is_rejected(self):
        with pytest.raises(SystemExit):
            build_parser().parse_args(["eventsToday", "-o", "yaml"])

    def test_calendars_are_repeatable(self):
        args = build_parser().parse_args(
            ["eventsToday", "--calendar", "Work", "--calendar", "Home"]
        )
        assert args.calendar == ["Work", "Home"]


class TestEndToEnd:
    """The exact invocation Librarian makes, against a synthetic database."""

    def test_events_today_json_against_a_real_database(self, builder, capsys):
        builder.add_event("Standup", datetime.combine(date.today(), datetime.min.time()).replace(hour=9))
        exit_code = main(["eventsToday", "-o", "json", "--db", str(builder.path)])
        assert exit_code == 0
        events = json.loads(capsys.readouterr().out)
        assert [e["title"] for e in events] == ["Standup"]

    def test_a_calendar_filter_is_applied(self, builder, capsys):
        builder.add_calendar(2, 1, "Home")
        today_at = lambda h: datetime.combine(date.today(), datetime.min.time()).replace(hour=h)
        builder.add_event("Work thing", today_at(9))
        builder.add_event("Home thing", today_at(10), calendar_id=2)
        main(["eventsToday", "-o", "json", "--calendar", "Home", "--db", str(builder.path)])
        events = json.loads(capsys.readouterr().out)
        assert [e["title"] for e in events] == ["Home thing"]

    def test_an_excluded_calendar_is_skipped(self, builder, capsys):
        builder.add_calendar(2, 1, "Home")
        today_at = lambda h: datetime.combine(date.today(), datetime.min.time()).replace(hour=h)
        builder.add_event("Work thing", today_at(9))
        builder.add_event("Home thing", today_at(10), calendar_id=2)
        main(["eventsToday", "-o", "json", "--exclude-calendar", "Home", "--db", str(builder.path)])
        events = json.loads(capsys.readouterr().out)
        assert [e["title"] for e in events] == ["Work thing"]

    def test_an_empty_day_is_an_empty_array_not_an_error(self, builder, capsys):
        exit_code = main(["eventsToday", "-o", "json", "--db", str(builder.path)])
        assert exit_code == 0
        assert json.loads(capsys.readouterr().out) == []


class TestErrors:
    def test_a_missing_database_exits_non_zero_with_a_message(self, tmp_path, capsys):
        exit_code = main(["eventsToday", "--db", str(tmp_path / "nope.sqlitedb")])
        assert exit_code == 1
        assert "does not exist" in capsys.readouterr().err

    def test_errors_never_surface_as_a_traceback(self, capsys):
        exit_code = main(["eventsWhenever"])
        assert exit_code == 1
        assert capsys.readouterr().err.startswith("calctl:")
