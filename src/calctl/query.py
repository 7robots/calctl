"""The one query that reads events out of the Calendar database.

Lifted in shape from icalPal, which has been chasing this schema for years. The
joins matter: `Location`, `Recurrence`, `ExceptionDate`, `Participant` and
`Identity` are all one-to-many, so the aggregation is done here with
`json_group_array` rather than by flattening rows in Python.

The schema is private and Apple can rename a column in any macOS release. The
query is therefore pinned rather than built dynamically, and `check_schema()`
fails loudly on a missing column instead of returning an empty day.
"""

from __future__ import annotations

import sqlite3

from .db import CalctlError

EVENT_QUERY = """
SELECT DISTINCT

CalendarItem.ROWID AS rowid,
CalendarItem.UUID AS uuid,
CalendarItem.summary AS title,
CalendarItem.description AS notes,
CalendarItem.url AS url,
CalendarItem.conference_url_detected AS conference_url,
CalendarItem.all_day AS all_day,
CalendarItem.status AS status,
CalendarItem.availability AS availability,
CalendarItem.invitation_status AS invitation_status,
CalendarItem.has_recurrences AS has_recurrences,
CalendarItem.orig_item_id AS orig_item_id,
CAST(CalendarItem.orig_date AS INT) AS orig_date,
CAST(CalendarItem.start_date AS INT) AS start_date,
CAST(CalendarItem.end_date AS INT) AS end_date,
CalendarItem.start_tz AS start_tz,
CalendarItem.end_tz AS end_tz,

Calendar.title AS calendar,
Calendar.subcal_url AS subcal_url,
Store.name AS account,
Store.type AS store_type,

Location.title AS location,
Location.address AS address,

Recurrence.frequency AS frequency,
Recurrence.interval AS interval,
Recurrence.count AS count,
Recurrence.week_start AS week_start,
Recurrence.specifier AS specifier,
CAST(Recurrence.end_date AS INT) AS recurrence_end_date,

json_group_array(DISTINCT CAST(ExceptionDate.date AS INT)) AS exception_dates,
json_group_array(DISTINCT Identity.display_name) AS attendees

FROM Store

JOIN Calendar ON Calendar.store_id = Store.ROWID
JOIN CalendarItem ON CalendarItem.calendar_id = Calendar.ROWID

LEFT OUTER JOIN Location ON Location.ROWID = CalendarItem.location_id
LEFT OUTER JOIN Recurrence ON Recurrence.owner_id = CalendarItem.ROWID
LEFT OUTER JOIN ExceptionDate ON ExceptionDate.owner_id = CalendarItem.ROWID
LEFT OUTER JOIN Participant ON Participant.owner_id = CalendarItem.ROWID
LEFT OUTER JOIN Identity ON Identity.ROWID = Participant.identity_id

WHERE Store.disabled IS NOT 1

GROUP BY CalendarItem.ROWID
"""

# Tables and the columns we read from each. Checked before the query runs so a
# schema change reports the specific column that moved.
#
# ROWID is deliberately absent: SQLite provides it implicitly, and it only shows
# up in PRAGMA table_info when a table happens to declare it -- which some of
# these do and others do not.
REQUIRED_COLUMNS = {
    "Store": ("name", "type", "disabled"),
    "Calendar": ("store_id", "title", "subcal_url"),
    "CalendarItem": (
        "UUID", "summary", "description", "url", "conference_url_detected",
        "all_day", "status", "availability", "invitation_status", "has_recurrences",
        "orig_item_id", "orig_date", "start_date", "end_date", "start_tz", "end_tz",
        "calendar_id", "location_id",
    ),
    "Location": ("title", "address"),
    "Recurrence": (
        "owner_id", "frequency", "interval", "count", "week_start",
        "specifier", "end_date",
    ),
    "ExceptionDate": ("owner_id", "date"),
    "Participant": ("owner_id", "identity_id"),
    "Identity": ("display_name",),
}


def check_schema(connection: sqlite3.Connection) -> None:
    """Verify every column the query reads is still present.

    Raises:
        CalctlError: A table or column is missing, naming what moved. Failing
            here is deliberate: a silently-empty result would read as "no
            meetings today", which is worse than an error.
    """
    missing = []
    for table, columns in REQUIRED_COLUMNS.items():
        rows = connection.execute(f"PRAGMA table_info({table})").fetchall()
        if not rows:
            missing.append(f"table {table}")
            continue
        present = {row[1] for row in rows}
        missing.extend(f"{table}.{c}" for c in columns if c not in present)

    if missing:
        raise CalctlError(
            "The Calendar database schema is not what calctl expects. Missing:\n  "
            + "\n  ".join(missing)
            + "\n\nThis usually means a macOS update moved something."
        )


def fetch_rows(connection: sqlite3.Connection) -> list[sqlite3.Row]:
    """Run the event query and return every row, one per calendar item."""
    check_schema(connection)
    try:
        return connection.execute(EVENT_QUERY).fetchall()
    except sqlite3.Error as exc:
        raise CalctlError(f"Query failed: {exc}") from exc
