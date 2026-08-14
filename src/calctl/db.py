"""Locating and opening Apple's Calendar database.

The store is private and undocumented, so everything here is deliberately
read-only: the database is opened through a `file:...?mode=ro` URI, which SQLite
enforces regardless of what the rest of the code does.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

# Seconds between the Unix epoch (1970-01-01) and Apple's reference date
# (2001-01-01). Every timestamp in the Calendar database counts from the latter,
# so reading one as a Unix timestamp lands 31 years in the past.
APPLE_EPOCH_OFFSET = 978_307_200

# Checked in order. The Group Containers path is where current macOS keeps the
# store; the second is the pre-Catalina location, still present on some systems.
DEFAULT_DB_PATHS = (
    "~/Library/Group Containers/group.com.apple.calendar/Calendar.sqlitedb",
    "~/Library/Calendars/Calendar.sqlitedb",
)

FULL_DISK_ACCESS_HINT = (
    "Your terminal needs Full Disk Access to read the Calendar database.\n"
    "Grant it in System Settings > Privacy & Security > Full Disk Access, then "
    "restart the terminal.\n"
    "Open directly with: open "
    "'x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles'"
)


class CalctlError(Exception):
    """Something went wrong that the user needs to know about."""


def find_database(explicit: str | os.PathLike[str] | None = None) -> Path:
    """Return the path to the Calendar database.

    An explicit path is reported rather than quietly replaced by a default, so a
    typo says so instead of silently reading a different database.

    Raises:
        CalctlError: The explicit path is unusable, or no default path exists.
    """
    if explicit:
        path = Path(explicit).expanduser()
        if not path.exists():
            raise CalctlError(f"Database does not exist: {path}")
        if not path.is_file():
            raise CalctlError(f"Database is not a file: {path}")
        return path

    tried = []
    for candidate in DEFAULT_DB_PATHS:
        path = Path(candidate).expanduser()
        tried.append(str(path))
        if path.is_file():
            return path

    raise CalctlError(
        "Could not find the Calendar database. Tried:\n  " + "\n  ".join(tried)
    )


def connect(path: Path) -> sqlite3.Connection:
    """Open the Calendar database read-only.

    Calendar.app writes to this database while we read it, so the connection is
    read-only and rows are never held across a transaction boundary.

    Raises:
        CalctlError: The database cannot be opened, with a Full Disk Access hint
            when the failure looks like the TCC denial that causes it.
    """
    # A permission failure surfaces from SQLite as a generic "unable to open"
    # error, so check readability directly to produce the message that actually
    # helps.
    if not os.access(path, os.R_OK):
        raise CalctlError(f"Cannot read {path}\n\n{FULL_DISK_ACCESS_HINT}")

    try:
        connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        raise CalctlError(f"Could not open {path}: {exc}\n\n{FULL_DISK_ACCESS_HINT}") from exc

    connection.row_factory = sqlite3.Row
    return connection
