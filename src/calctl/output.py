"""Output formats."""

from __future__ import annotations

import json

from .model import Occurrence


def as_json(occurrences: list[Occurrence]) -> str:
    """Serialize as a JSON array, one object per occurrence."""
    return json.dumps([o.to_dict() for o in occurrences], indent=2, ensure_ascii=False)


def as_text(occurrences: list[Occurrence]) -> str:
    """Format for a human reading a terminal."""
    if not occurrences:
        return "Nothing."

    lines = []
    current_day = None
    for occurrence in occurrences:
        day = occurrence.start.date()
        if day != current_day:
            if current_day is not None:
                lines.append("")
            lines.append(occurrence.start.strftime("%A, %B %-d, %Y"))
            current_day = day

        if occurrence.all_day:
            when = "all day"
        else:
            when = (
                f"{occurrence.start.strftime('%-I:%M %p')}"
                f" - {occurrence.end.strftime('%-I:%M %p')}"
            )

        lines.append(f"  {occurrence.title or '(no title)'}")
        detail = when
        if occurrence.calendar:
            detail += f"  [{occurrence.calendar}]"
        lines.append(f"    {detail}")
        if occurrence.location:
            lines.append(f"    {occurrence.location}")

    return "\n".join(lines)


FORMATTERS = {"json": as_json, "text": as_text}
