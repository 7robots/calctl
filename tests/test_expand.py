"""Expansion: recurrence, exceptions, detached occurrences, multi-day, all-day."""

from __future__ import annotations

from datetime import datetime, timedelta

from calctl.cli import day_bounds
from calctl.db import connect
from calctl.expand import expand
from calctl.query import fetch_rows


def occurrences_on(builder, first, last=None):
    """Expand the builder's database over a day range and return the results."""
    connection = connect(builder.path)
    try:
        rows = fetch_rows(connection)
    finally:
        connection.close()
    start, end = day_bounds(first, last or first)
    return expand(rows, start, end)


def titles_on(builder, first, last=None):
    return [o.title for o in occurrences_on(builder, first, last)]


def starts_on(builder, first, last=None):
    return [o.start.strftime("%Y-%m-%d %H:%M") for o in occurrences_on(builder, first, last)]


class TestSingleEvents:
    def test_a_plain_event_is_reported_on_its_day(self, builder):
        builder.add_event("Standup", datetime(2026, 3, 10, 9, 30))
        assert titles_on(builder, datetime(2026, 3, 10).date()) == ["Standup"]

    def test_an_event_on_another_day_is_not_reported(self, builder):
        builder.add_event("Standup", datetime(2026, 3, 10, 9, 30))
        assert titles_on(builder, datetime(2026, 3, 11).date()) == []

    def test_a_canceled_event_is_dropped(self, builder):
        builder.add_event("Canceled: Standup", datetime(2026, 3, 10, 9, 30), status=3)
        builder.add_event("Standup", datetime(2026, 3, 10, 9, 30))
        assert titles_on(builder, datetime(2026, 3, 10).date()) == ["Standup"]

    def test_an_event_in_a_disabled_store_is_dropped(self, builder):
        builder.add_store(2, "Disabled Account", disabled=1)
        builder.add_calendar(2, 2, "Old")
        builder.add_event("Gone", datetime(2026, 3, 10, 9, 30), calendar_id=2)
        builder.add_event("Here", datetime(2026, 3, 10, 9, 30))
        assert titles_on(builder, datetime(2026, 3, 10).date()) == ["Here"]

    def test_an_event_running_past_midnight_appears_on_both_days(self, builder):
        builder.add_event(
            "Long call", datetime(2026, 3, 10, 23, 0), duration=timedelta(hours=2)
        )
        assert titles_on(builder, datetime(2026, 3, 10).date()) == ["Long call"]
        assert titles_on(builder, datetime(2026, 3, 11).date()) == ["Long call"]

    def test_results_are_sorted_by_start(self, builder):
        builder.add_event("Later", datetime(2026, 3, 10, 15, 0))
        builder.add_event("Earlier", datetime(2026, 3, 10, 9, 0))
        assert titles_on(builder, datetime(2026, 3, 10).date()) == ["Earlier", "Later"]


class TestMultiDay:
    def test_a_multi_day_event_is_reported_on_each_day(self, builder):
        builder.add_event(
            "Conference",
            datetime(2026, 3, 10, 9, 0),
            end=datetime(2026, 3, 12, 17, 0),
        )
        for day in (10, 11, 12):
            assert titles_on(builder, datetime(2026, 3, day).date()) == ["Conference"]

    def test_each_day_of_a_multi_day_event_ends_at_235959(self, builder):
        builder.add_event(
            "Conference",
            datetime(2026, 3, 10, 9, 0),
            end=datetime(2026, 3, 12, 17, 0),
        )
        [occurrence] = occurrences_on(builder, datetime(2026, 3, 10).date())
        assert occurrence.end.strftime("%H:%M:%S") == "23:59:59"

    def test_continuation_days_are_numbered(self, builder):
        builder.add_event(
            "Conference",
            datetime(2026, 3, 10, 9, 0),
            end=datetime(2026, 3, 12, 17, 0),
        )
        [second] = occurrences_on(builder, datetime(2026, 3, 11).date())
        assert second.daynum == 2

    def test_a_single_day_event_has_no_daynum(self, builder):
        builder.add_event("Standup", datetime(2026, 3, 10, 9, 30))
        [occurrence] = occurrences_on(builder, datetime(2026, 3, 10).date())
        assert occurrence.daynum is None


class TestAllDay:
    def test_an_all_day_event_lands_on_its_intended_day(self, builder):
        # Stored as UTC midnight of the intended day, which is how Calendar does it.
        builder.add_event(
            "Holiday",
            datetime(2026, 7, 4, 0, 0),
            end=datetime(2026, 7, 4, 23, 59, 59),
            all_day=True,
        )
        assert starts_on(builder, datetime(2026, 7, 4).date()) == ["2026-07-04 00:00"]

    def test_a_multi_day_all_day_event_covers_every_intended_day(self, builder):
        # The case icalPal gets wrong: its sctime lags a day from the second day on.
        builder.add_event(
            "Vacation",
            datetime(2026, 8, 20, 0, 0),
            end=datetime(2026, 8, 23, 23, 59, 59),
            all_day=True,
        )
        for day in (20, 21, 22, 23):
            assert titles_on(builder, datetime(2026, 8, day).date()) == ["Vacation"], day

    def test_a_multi_day_all_day_event_stops_after_its_last_day(self, builder):
        builder.add_event(
            "Vacation",
            datetime(2026, 8, 20, 0, 0),
            end=datetime(2026, 8, 23, 23, 59, 59),
            all_day=True,
        )
        assert titles_on(builder, datetime(2026, 8, 24).date()) == []


class TestFloatingTime:
    def test_a_floating_event_keeps_its_intended_clock_time(self, builder):
        # Birthdays are stored this way: the wall clock is pinned to UTC, and
        # reading it as an absolute instant lands it on the previous evening.
        builder.add_event("Birthday", datetime(2026, 5, 9, 0, 0), floating=True)
        assert starts_on(builder, datetime(2026, 5, 9).date()) == ["2026-05-09 00:00"]


class TestRecurrence:
    def test_a_weekly_series_repeats_on_its_weekday(self, builder):
        builder.add_event(
            "Weekly sync", datetime(2026, 3, 2, 10, 0), frequency=2, specifier="D=0MO"
        )
        assert titles_on(builder, datetime(2026, 3, 9).date()) == ["Weekly sync"]
        assert titles_on(builder, datetime(2026, 3, 16).date()) == ["Weekly sync"]
        assert titles_on(builder, datetime(2026, 3, 10).date()) == []

    def test_a_weekly_series_can_name_several_weekdays(self, builder):
        builder.add_event(
            "Standup",
            datetime(2026, 3, 2, 9, 0),
            frequency=2,
            specifier="D=0MO,0WE,0FR",
        )
        assert titles_on(builder, datetime(2026, 3, 4).date()) == ["Standup"]
        assert titles_on(builder, datetime(2026, 3, 6).date()) == ["Standup"]
        assert titles_on(builder, datetime(2026, 3, 5).date()) == []

    def test_interval_is_honored(self, builder):
        builder.add_event(
            "Biweekly",
            datetime(2026, 3, 2, 10, 0),
            frequency=2,
            interval=2,
            specifier="D=0MO",
        )
        assert titles_on(builder, datetime(2026, 3, 16).date()) == ["Biweekly"]
        assert titles_on(builder, datetime(2026, 3, 9).date()) == []

    def test_a_monthly_nth_weekday_series_repeats(self, builder):
        builder.add_event(
            "First Thursday",
            datetime(2026, 1, 1, 15, 0),
            frequency=3,
            specifier="D=+1TH",
        )
        # First Thursdays of February and March 2026.
        assert titles_on(builder, datetime(2026, 2, 5).date()) == ["First Thursday"]
        assert titles_on(builder, datetime(2026, 3, 5).date()) == ["First Thursday"]

    def test_a_monthly_series_honors_interval(self, builder):
        """The case icalPal gets wrong: it applies the specifier to every month.

        A quarterly series must not appear in the months between its occurrences.
        """
        builder.add_event(
            "Quarterly",
            datetime(2026, 1, 15, 13, 0),
            frequency=3,
            interval=3,
            specifier="D=+3TH",
        )
        assert titles_on(builder, datetime(2026, 4, 16).date()) == ["Quarterly"]
        # Third Thursdays of the two intervening months, which are not occurrences.
        assert titles_on(builder, datetime(2026, 2, 19).date()) == []
        assert titles_on(builder, datetime(2026, 3, 19).date()) == []

    def test_a_monthly_series_is_reported_once_across_a_dst_change(self, builder):
        """The other icalPal bug: a DST shift makes it emit the occurrence twice."""
        builder.add_event(
            "First Thursday",
            datetime(2026, 1, 1, 15, 0),
            frequency=3,
            specifier="D=+1TH",
        )
        # August is on the far side of the spring DST change from January.
        assert starts_on(builder, datetime(2026, 8, 6).date()) == ["2026-08-06 15:00"]

    def test_a_series_keeps_its_clock_time_across_a_dst_change(self, builder):
        builder.add_event(
            "Weekly sync", datetime(2026, 2, 2, 10, 0), frequency=2, specifier="D=0MO"
        )
        assert starts_on(builder, datetime(2026, 4, 6).date()) == ["2026-04-06 10:00"]

    def test_a_daily_series_repeats_every_day(self, builder):
        builder.add_event("Daily", datetime(2026, 3, 2, 8, 0), frequency=1)
        for day in (2, 3, 4):
            assert titles_on(builder, datetime(2026, 3, day).date()) == ["Daily"]

    def test_a_yearly_series_repeats_annually(self, builder):
        builder.add_event("Anniversary", datetime(2024, 6, 15, 12, 0), frequency=4)
        assert titles_on(builder, datetime(2026, 6, 15).date()) == ["Anniversary"]

    def test_count_limits_the_series(self, builder):
        builder.add_event(
            "Three times",
            datetime(2026, 3, 2, 10, 0),
            frequency=2,
            count=3,
            specifier="D=0MO",
        )
        assert titles_on(builder, datetime(2026, 3, 16).date()) == ["Three times"]
        assert titles_on(builder, datetime(2026, 3, 23).date()) == []

    def test_an_end_date_stops_the_series(self, builder):
        builder.add_event(
            "Until April",
            datetime(2026, 3, 2, 10, 0),
            frequency=2,
            specifier="D=0MO",
            recurrence_end=datetime(2026, 3, 20, 23, 59, 59),
        )
        assert titles_on(builder, datetime(2026, 3, 16).date()) == ["Until April"]
        assert titles_on(builder, datetime(2026, 3, 23).date()) == []

    def test_an_all_day_series_stops_at_its_end_date(self, builder):
        """icalPal keeps going past the end date for all-day series.

        The end date is stored in the same UTC frame as the event, so reading it
        as local time pushes it later and lets occurrences through.
        """
        builder.add_event(
            "Density Days",
            datetime(2026, 1, 8, 0, 0),
            end=datetime(2026, 1, 8, 23, 59, 59),
            all_day=True,
            frequency=3,
            specifier="D=+2TH",
            recurrence_end=datetime(2026, 3, 12, 23, 59, 59),
        )
        # Second Thursdays: February is inside, April is past the end.
        assert titles_on(builder, datetime(2026, 2, 12).date()) == ["Density Days"]
        assert titles_on(builder, datetime(2026, 4, 9).date()) == []

    def test_an_all_day_series_repeats_on_the_right_dates(self, builder):
        builder.add_event(
            "Density Days",
            datetime(2026, 1, 8, 0, 0),
            end=datetime(2026, 1, 8, 23, 59, 59),
            all_day=True,
            frequency=3,
            specifier="D=+2TH",
        )
        assert starts_on(builder, datetime(2026, 3, 12).date()) == ["2026-03-12 00:00"]

    def test_a_recurring_row_with_no_recurrence_falls_back_to_one_event(self, builder):
        """A `has_recurrences` flag with no usable rule must not hide the event."""
        rowid = builder.add_event("Orphan", datetime(2026, 3, 10, 9, 0))
        builder.connection.execute(
            "UPDATE CalendarItem SET has_recurrences = 1 WHERE ROWID = ?", (rowid,)
        )
        builder.connection.commit()
        assert titles_on(builder, datetime(2026, 3, 10).date()) == ["Orphan"]


class TestExceptions:
    def test_an_exception_date_removes_that_occurrence(self, builder):
        builder.add_event(
            "Weekly sync",
            datetime(2026, 3, 2, 10, 0),
            frequency=2,
            specifier="D=0MO",
            exceptions=[datetime(2026, 3, 16, 10, 0)],
        )
        assert titles_on(builder, datetime(2026, 3, 9).date()) == ["Weekly sync"]
        assert titles_on(builder, datetime(2026, 3, 16).date()) == []
        assert titles_on(builder, datetime(2026, 3, 23).date()) == ["Weekly sync"]


class TestDetachedOccurrences:
    def test_a_moved_occurrence_is_not_reported_twice(self, builder):
        master = builder.add_event(
            "Weekly sync", datetime(2026, 3, 2, 10, 0), frequency=2, specifier="D=0MO"
        )
        builder.add_event(
            "Weekly sync",
            datetime(2026, 3, 16, 14, 0),
            orig_item_id=master,
            orig_date=datetime(2026, 3, 16, 10, 0),
        )
        assert starts_on(builder, datetime(2026, 3, 16).date()) == ["2026-03-16 14:00"]

    def test_the_series_is_untouched_on_other_days(self, builder):
        master = builder.add_event(
            "Weekly sync", datetime(2026, 3, 2, 10, 0), frequency=2, specifier="D=0MO"
        )
        builder.add_event(
            "Weekly sync",
            datetime(2026, 3, 16, 14, 0),
            orig_item_id=master,
            orig_date=datetime(2026, 3, 16, 10, 0),
        )
        assert starts_on(builder, datetime(2026, 3, 23).date()) == ["2026-03-23 10:00"]

    def test_an_occurrence_moved_to_another_day_appears_there(self, builder):
        master = builder.add_event(
            "Weekly sync", datetime(2026, 3, 2, 10, 0), frequency=2, specifier="D=0MO"
        )
        builder.add_event(
            "Weekly sync",
            datetime(2026, 3, 18, 10, 0),
            orig_item_id=master,
            orig_date=datetime(2026, 3, 16, 10, 0),
        )
        assert titles_on(builder, datetime(2026, 3, 16).date()) == []
        assert titles_on(builder, datetime(2026, 3, 18).date()) == ["Weekly sync"]


class TestWindowBounds:
    def test_a_range_covers_every_day_in_it(self, builder):
        builder.add_event("Monday", datetime(2026, 3, 9, 10, 0))
        builder.add_event("Wednesday", datetime(2026, 3, 11, 10, 0))
        assert titles_on(
            builder, datetime(2026, 3, 9).date(), datetime(2026, 3, 11).date()
        ) == ["Monday", "Wednesday"]

    def test_an_event_at_the_last_second_of_the_window_is_excluded(self, builder):
        builder.add_event("Midnight", datetime(2026, 3, 10, 23, 59, 59))
        assert titles_on(builder, datetime(2026, 3, 10).date()) == []

    def test_an_event_at_the_first_second_of_the_window_is_included(self, builder):
        builder.add_event("Midnight", datetime(2026, 3, 10, 0, 0, 0))
        assert titles_on(builder, datetime(2026, 3, 10).date()) == ["Midnight"]


class TestFields:
    def test_details_come_through(self, builder):
        builder.add_event(
            "Review",
            datetime(2026, 3, 10, 10, 0),
            location="Room 4",
            attendees=["Ada", "Grace"],
            notes="Bring the deck",
        )
        [occurrence] = occurrences_on(builder, datetime(2026, 3, 10).date())
        assert occurrence.location == "Room 4"
        assert sorted(occurrence.attendees) == ["Ada", "Grace"]
        assert occurrence.notes == "Bring the deck"
        assert occurrence.calendar == "Work"
        assert occurrence.account == "Test Account"

    def test_an_event_with_no_attendees_has_an_empty_list(self, builder):
        builder.add_event("Solo", datetime(2026, 3, 10, 10, 0))
        [occurrence] = occurrences_on(builder, datetime(2026, 3, 10).date())
        assert occurrence.attendees == []

    def test_recurring_is_reported(self, builder):
        builder.add_event(
            "Weekly sync", datetime(2026, 3, 2, 10, 0), frequency=2, specifier="D=0MO"
        )
        builder.add_event("One off", datetime(2026, 3, 2, 14, 0))
        flags = {o.title: o.has_recurrences for o in occurrences_on(builder, datetime(2026, 3, 2).date())}
        assert flags == {"Weekly sync": True, "One off": False}
