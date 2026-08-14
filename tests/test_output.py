"""Output format, including the contract consumers depend on."""

from __future__ import annotations

import json
from datetime import datetime

from calctl.cli import day_bounds
from calctl.db import connect
from calctl.expand import expand
from calctl.output import as_json, as_text
from calctl.query import fetch_rows

# The keys Librarian's `calendar._parse_event()` reads. Anything that drops one
# of these silently breaks the Calendar tool, so they are pinned here.
LIBRARIAN_KEYS = (
    "UUID", "title", "sctime", "ectime", "calendar", "location", "notes",
    "attendees", "has_recurrences",
)


def occurrences(builder, day):
    connection = connect(builder.path)
    try:
        rows = fetch_rows(connection)
    finally:
        connection.close()
    start, end = day_bounds(day, day)
    return expand(rows, start, end)


class TestJSONContract:
    def test_every_key_a_consumer_reads_is_present(self, builder):
        builder.add_event("Review", datetime(2026, 3, 10, 10, 0), attendees=["Ada"])
        [event] = json.loads(as_json(occurrences(builder, datetime(2026, 3, 10).date())))
        for key in LIBRARIAN_KEYS:
            assert key in event, key

    def test_sctime_is_parseable_in_the_format_consumers_expect(self, builder):
        builder.add_event("Review", datetime(2026, 3, 10, 10, 0))
        [event] = json.loads(as_json(occurrences(builder, datetime(2026, 3, 10).date())))
        parsed = datetime.strptime(event["sctime"], "%Y-%m-%d %H:%M:%S %z")
        assert parsed.strftime("%Y-%m-%d %H:%M") == "2026-03-10 10:00"
        assert parsed.tzinfo is not None

    def test_ectime_carries_the_end(self, builder):
        builder.add_event("Review", datetime(2026, 3, 10, 10, 0))
        [event] = json.loads(as_json(occurrences(builder, datetime(2026, 3, 10).date())))
        parsed = datetime.strptime(event["ectime"], "%Y-%m-%d %H:%M:%S %z")
        assert parsed.strftime("%H:%M") == "11:00"

    def test_uuid_is_the_calendar_item_uuid(self, builder):
        """Librarian keys event-to-note associations on this, so it must be stable."""
        builder.add_event("Review", datetime(2026, 3, 10, 10, 0), uuid="STABLE-UUID")
        [event] = json.loads(as_json(occurrences(builder, datetime(2026, 3, 10).date())))
        assert event["UUID"] == "STABLE-UUID"

    def test_recurring_occurrences_share_the_series_uuid(self, builder):
        builder.add_event(
            "Weekly",
            datetime(2026, 3, 2, 10, 0),
            frequency=2,
            specifier="D=0MO",
            uuid="SERIES",
        )
        for day in (9, 16):
            [event] = json.loads(as_json(occurrences(builder, datetime(2026, 3, day).date())))
            assert event["UUID"] == "SERIES"

    def test_attendees_is_a_list_of_strings(self, builder):
        builder.add_event("Review", datetime(2026, 3, 10, 10, 0), attendees=["Ada", "Grace"])
        [event] = json.loads(as_json(occurrences(builder, datetime(2026, 3, 10).date())))
        assert sorted(event["attendees"]) == ["Ada", "Grace"]

    def test_has_recurrences_is_an_integer_flag(self, builder):
        builder.add_event("One off", datetime(2026, 3, 10, 10, 0))
        [event] = json.loads(as_json(occurrences(builder, datetime(2026, 3, 10).date())))
        assert event["has_recurrences"] == 0

    def test_an_empty_day_is_an_empty_array(self, builder):
        assert json.loads(as_json([])) == []

    def test_timestamps_round_trip_through_the_apple_epoch(self, builder):
        builder.add_event("Review", datetime(2026, 3, 10, 10, 0))
        [event] = json.loads(as_json(occurrences(builder, datetime(2026, 3, 10).date())))
        from calctl.db import APPLE_EPOCH_OFFSET

        assert event["start_date"] + APPLE_EPOCH_OFFSET == event["sseconds"]


class TestText:
    def test_an_empty_day_says_so(self):
        assert as_text([]) == "Nothing."

    def test_the_day_is_a_heading(self, builder):
        builder.add_event("Review", datetime(2026, 3, 10, 10, 0))
        output = as_text(occurrences(builder, datetime(2026, 3, 10).date()))
        assert "Tuesday, March 10, 2026" in output

    def test_a_timed_event_shows_its_range(self, builder):
        builder.add_event("Review", datetime(2026, 3, 10, 10, 0))
        output = as_text(occurrences(builder, datetime(2026, 3, 10).date()))
        assert "10:00 AM - 11:00 AM" in output

    def test_an_all_day_event_says_all_day(self, builder):
        builder.add_event(
            "Holiday",
            datetime(2026, 7, 3, 0, 0),
            end=datetime(2026, 7, 3, 23, 59, 59),
            all_day=True,
        )
        output = as_text(occurrences(builder, datetime(2026, 7, 3).date()))
        assert "all day" in output

    def test_the_calendar_and_location_appear(self, builder):
        builder.add_event("Review", datetime(2026, 3, 10, 10, 0), location="Room 4")
        output = as_text(occurrences(builder, datetime(2026, 3, 10).date()))
        assert "[Work]" in output
        assert "Room 4" in output

    def test_an_untitled_event_is_labeled(self, builder):
        builder.add_event("", datetime(2026, 3, 10, 10, 0))
        output = as_text(occurrences(builder, datetime(2026, 3, 10).date()))
        assert "(no title)" in output
