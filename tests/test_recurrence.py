"""Specifier parsing and rule construction."""

from __future__ import annotations

from datetime import datetime

import pytest
from dateutil.rrule import MONTHLY, WEEKLY

from calctl.recurrence import build_rule, parse_specifier


class TestParseSpecifier:
    def test_an_empty_specifier_parses_to_nothing(self):
        parsed = parse_specifier(None)
        assert parsed.weekdays == []
        assert parsed.monthdays == []
        assert parsed.months == []
        assert parsed.setpos is None

    def test_days_of_the_week(self):
        assert parse_specifier("D=0MO,0WE").weekdays == ["0MO", "0WE"]

    def test_days_of_the_month(self):
        assert parse_specifier("M=1,15").monthdays == [1, 15]

    def test_months_of_the_year(self):
        assert parse_specifier("O=3,9").months == [3, 9]

    def test_nth(self):
        assert parse_specifier("S=-1").setpos == -1

    def test_several_clauses(self):
        parsed = parse_specifier("O=3;D=0FR;S=-1")
        assert parsed.months == [3]
        assert parsed.weekdays == ["0FR"]
        assert parsed.setpos == -1

    def test_an_unknown_clause_is_collected_not_fatal(self):
        """An unrecognized key must not discard the rest of the rule.

        Dropping the whole rule would hide the event; keeping the rest shows it,
        possibly on the wrong days, which is the lesser failure.
        """
        parsed = parse_specifier("D=0MO;Z=whatever")
        assert parsed.weekdays == ["0MO"]
        assert parsed.unknown == ["Z=whatever"]

    def test_a_malformed_clause_does_not_raise(self):
        assert parse_specifier("D=0MO;;garbage").weekdays == ["0MO"]


class TestWeekdayTokens:
    """A leading 0 is an absent ordinal, not the zeroth week.

    Asserted on the dates a rule generates rather than on dateutil's internals,
    so the tests describe the behavior the specifier is supposed to produce.
    """

    @staticmethod
    def dates(rule, first, last):
        return [d.date().isoformat() for d in rule.between(first, last, inc=True)]

    def test_a_zero_ordinal_means_every_such_weekday(self):
        rule = build_rule(
            dtstart=datetime(2026, 3, 2, 10, 0),
            frequency=2,
            interval=1,
            specifier="D=0MO",
        )
        assert self.dates(rule, datetime(2026, 3, 1), datetime(2026, 3, 31)) == [
            "2026-03-02", "2026-03-09", "2026-03-16", "2026-03-23", "2026-03-30",
        ]

    def test_a_positive_ordinal_selects_the_nth_weekday(self):
        rule = build_rule(
            dtstart=datetime(2026, 1, 1, 10, 0),
            frequency=3,
            interval=1,
            specifier="D=+1TH",
        )
        # First Thursday of each month.
        assert self.dates(rule, datetime(2026, 1, 1), datetime(2026, 4, 30)) == [
            "2026-01-01", "2026-02-05", "2026-03-05", "2026-04-02",
        ]

    def test_a_negative_ordinal_counts_from_the_end(self):
        rule = build_rule(
            dtstart=datetime(2026, 1, 1, 10, 0),
            frequency=3,
            interval=1,
            specifier="D=-1FR",
        )
        # Last Friday of each month.
        assert self.dates(rule, datetime(2026, 1, 1), datetime(2026, 3, 31)) == [
            "2026-01-30", "2026-02-27", "2026-03-27",
        ]

    def test_an_unknown_day_code_is_skipped(self):
        rule = build_rule(
            dtstart=datetime(2026, 3, 2, 10, 0),
            frequency=2,
            interval=1,
            specifier="D=0XX,0MO",
        )
        assert self.dates(rule, datetime(2026, 3, 1), datetime(2026, 3, 10)) == [
            "2026-03-02", "2026-03-09",
        ]


class TestBuildRule:
    @pytest.mark.parametrize(
        "frequency,expected", [(1, 3), (2, WEEKLY), (3, MONTHLY), (4, 0)]
    )
    def test_frequency_is_one_based(self, frequency, expected):
        """Apple numbers (daily, weekly, monthly, yearly) from 1, not 0."""
        rule = build_rule(dtstart=datetime(2026, 3, 2), frequency=frequency, interval=1)
        assert rule._freq == expected

    def test_an_unknown_frequency_yields_no_rule(self):
        assert build_rule(dtstart=datetime(2026, 3, 2), frequency=99, interval=1) is None

    def test_a_missing_frequency_yields_no_rule(self):
        assert build_rule(dtstart=datetime(2026, 3, 2), frequency=None, interval=1) is None

    def test_an_absent_interval_defaults_to_one(self):
        rule = build_rule(dtstart=datetime(2026, 3, 2), frequency=2, interval=None)
        assert rule._interval == 1

    def test_a_zero_interval_defaults_to_one(self):
        """A zero interval would make rrule loop forever."""
        rule = build_rule(dtstart=datetime(2026, 3, 2), frequency=2, interval=0)
        assert rule._interval == 1

    def test_a_zero_count_means_unbounded(self):
        rule = build_rule(dtstart=datetime(2026, 3, 2), frequency=2, interval=1, count=0)
        assert rule._count is None

    def test_a_positive_count_is_applied(self):
        rule = build_rule(dtstart=datetime(2026, 3, 2), frequency=2, interval=1, count=5)
        assert rule._count == 5

    def test_monthdays_and_months_reach_the_rule(self):
        rule = build_rule(
            dtstart=datetime(2026, 1, 1),
            frequency=4,
            interval=1,
            specifier="M=15;O=6",
        )
        assert rule._bymonthday == (15,)
        assert rule._bymonth == (6,)

    def test_setpos_reaches_the_rule(self):
        rule = build_rule(
            dtstart=datetime(2026, 1, 1), frequency=3, interval=1, specifier="D=0FR;S=-1"
        )
        assert rule._bysetpos == (-1,)

    def test_a_sunday_week_start_is_honored(self):
        rule = build_rule(
            dtstart=datetime(2026, 3, 2), frequency=2, interval=1, week_start=0
        )
        assert rule._wkst == 6  # dateutil counts from Monday; Apple from Sunday

    def test_an_unset_week_start_is_left_alone(self):
        """Apple writes 7 for "not set", which is not a weekday."""
        rule = build_rule(
            dtstart=datetime(2026, 3, 2), frequency=2, interval=1, week_start=7
        )
        assert rule is not None
