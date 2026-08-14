# calctl

Read macOS Calendar events from the command line, as JSON. A small, dependency-light
replacement for [icalPal](https://github.com/ajrosen/icalPal) covering the part
[Librarian](https://github.com/7robots/librarian) actually uses.

```console
$ calctl eventsToday
Friday, August 14, 2026
  Bugpocalypse Tiger Team
    9:00 AM - 10:00 AM  [Calendar]
  Virtualization StandUP
    9:45 AM - 10:00 AM  [Calendar]

$ calctl eventsToday -o json | jq '.[0].title'
"Bugpocalypse Tiger Team"
```

## Install

```bash
uv sync
uv run calctl eventsToday
```

## Why this exists

Librarian's Calendar tool shelled out to icalPal, a Ruby gem. In August 2026 it
broke — not its logic, its toolchain. Homebrew stopped trusting the third-party tap
the formula came from, so it could no longer read the formula, so it no longer knew
icalpal depended on Ruby, so a cleanup pass removed Ruby as an orphan. The gem was
left pointing at an interpreter that was no longer there.

The interesting part is that none of that was visible from Librarian. It was a
dependency two layers down that we neither controlled nor could see.

The port removes that class of failure. It is not about speed, and not about
icalPal's code, which is good.

## How it works

There is no Apple framework involved. Despite appearances, icalPal never touches
EventKit either — `lib/EventKit.rb` is a hand-transcribed table of constants, and
`ext/extconf.rb` writes a fake Makefile and exits. The real access path is one
line of read-only SQLite against Apple's private store:

    ~/Library/Group Containers/group.com.apple.calendar/Calendar.sqlitedb

So calctl needs no Swift, no Objective-C and no PyObjC. It reads that database
read-only through a `file:...?mode=ro` URI and expands recurrence in Python.

**Why not EventKit?** Reading does not require it, and a plain CLI is the worst
possible client for it: no bundle identifier and no `Info.plist` means no TCC
consent prompt, which is why tools that *write* to Apple's stores carry hundreds
of lines of permission plumbing. Reading via SQLite rides on the Full Disk Access
the terminal already holds.

**Full Disk Access is still required.** calctl inherits the terminal's grant; it
does not prompt for its own. If you see a permissions error, grant Full Disk
Access to your terminal and restart it.

## Recurrence

The one genuinely hard part. Apple stores repetition as numeric
`frequency`/`interval`/`count` plus a proprietary `specifier` string, which maps
almost directly onto RFC 5545 — so `dateutil.rrule` does the expansion rather
than hand-rolled date walking:

| Apple | RFC 5545 |
|---|---|
| `D=MO,WE` | `BYDAY=MO,WE` |
| `D=+1TH` | `BYDAY=+1TH` |
| `M=1,15` | `BYMONTHDAY=1,15` |
| `O=3` | `BYMONTH=3` |
| `S=-1` | `BYSETPOS=-1` |
| `frequency` / `interval` | `FREQ` / `INTERVAL` |
| `count` / `end_date` | `COUNT` / `UNTIL` |
| `ExceptionDate` rows | `EXDATE` |

A leading `0` on a day token (`D=0TH`) is an absent ordinal — "every Thursday" —
not the zeroth week.

Expansion runs on naive wall-clock times and each result is localized
afterwards, so a 10:00 meeting stays at 10:00 across a daylight-saving change.

### All-day events are dated, not timed

They are stored as midnight UTC of the intended day, and reported that way. The
window test for them compares **dates**, not instants — because an all-day event
stamped UTC overlaps *two* local days, which is how "tomorrow's birthday" ends up
on today's list and how a four-day trip gets counted twice on its first day. An
all-day event belongs to the days it names, whatever offset the reader is in.

### `OccurrenceCache` is not usable for this

The schema contains Apple's own pre-expanded occurrences, which looks like a way
to skip recurrence entirely. It is not, and this was measured rather than
assumed: only **265 of 763** recurring series in a real database have any rows
there at all, and over a ±60 day window the table misses **98 of 813** events
that rule-based expansion finds. It is a cache Calendar.app maintains for its own
purposes, and an absence in it cannot be distinguished from "no event".

## Divergences from icalPal

Measured over a ±60 day window against a real calendar with `tools/compare_icalpal.py`:
**824 occurrences from calctl, 848 from icalPal.** Every difference was arbitrated
against Apple's own `OccurrenceCache` — an independent oracle, since it is written
by Calendar.app rather than by either tool — and in every case calctl was right.

Four distinct icalPal bugs account for all of it:

1. **`interval` is ignored for specifier-based monthly rules.** With no `O=`
   clause, icalPal expands the specifier across *all twelve months*, gated only
   by the query window, so a quarterly meeting appears monthly. A series set to
   "third Thursday, every 3 months" was reported in the two intervening months
   too.
2. **Monthly series are double-reported across a DST change.** The same
   occurrence comes back twice, an hour apart — 15:00 *and* 16:00 for a meeting
   that happens once.
3. **The recurrence end date is ignored for all-day series.** The end is stored
   in the event's UTC frame; reading it as local time pushes it later and lets
   occurrences through. One series that ended in July 2026 was still being
   reported in October.
4. **`sctime` lags a day on multi-day all-day events.** Day one is stamped UTC,
   but from day two the value is re-derived in local time, so `sctime` and
   `sdate` disagree. A stay from 8/20 to 8/23 reports `sctime` dates of 8/20,
   8/20, 8/21, 8/22. Consumers that read `sctime` — Librarian does — put these
   events on the wrong day.

A related observation: because the specifier expansion is gated by the query
window, **icalPal's answer for a given day can change depending on the range you
asked for.** A date that shows an occurrence inside a wide range shows none when
queried on its own.

Deliberate matches, on the other hand:

- **Canceled events are dropped**, as icalPal does unconditionally
  (`bin/icalPal:197`). `CalendarItem.status = 3`.
- **Multi-day timed events repeat per day**, each day clipped to 23:59:59, and
  keep the original start's time of day on continuation days. This is icalPal's
  behavior; it is arguably wrong, but changing it changes what consumers display,
  so it is left alone deliberately.

And one intentional difference in reading the data:

- **`count` is read as RFC 5545 `COUNT`** — a number of occurrences. icalPal
  counts frequency steps instead, which differs for rules that emit several
  occurrences per step (`FREQ=WEEKLY;BYDAY=MO,WE,FR`).

## The schema is private

Apple can rename a column in any macOS release. Mitigations, rather than a
pretense that this is safe:

- The query is pinned, not built dynamically.
- `query.check_schema()` runs first and names the specific column that moved.
- A missing column is a loud error, never an empty result — "no meetings today"
  is the worst possible way to report a broken read.

## Tests

```bash
uv run pytest
```

Tests build a synthetic Calendar database rather than reading yours, so they run
anywhere and do not need Full Disk Access.
