"""Month calendar of loan deadlines (pure functions, no database or Flask).

An event is a pickup (an approved loan starts) or a due date (it must come back).
`month()` lays them out as weeks of days for the calendar grid, and `agenda()`
lists the next ones in date order (overdue first) for small screens.
"""

import calendar
from dataclasses import dataclass
from datetime import date

AGENDA_LENGTH = 12


@dataclass(frozen=True)
class Event:
    on: str            # ISO date
    kind: str          # "pickup" or "due"
    loan: dict         # annotated borrow request (has role, item_title, is_overdue, ...)

    @property
    def overdue(self) -> bool:
        return self.kind == "due" and bool(self.loan.get("is_overdue"))


@dataclass
class Day:
    on: date
    in_month: bool
    is_today: bool
    events: list


def parse_month(value: str | None, today: date) -> tuple[int, int]:
    """'2026-12' -> (2026, 12). Anything missing or invalid means the current month."""
    try:
        year, month = (int(part) for part in (value or "").split("-"))
        if 1 <= month <= 12 and 2000 <= year <= 2100:
            return year, month
    except ValueError:
        pass
    return today.year, today.month


def shift(year: int, month: int, delta: int) -> str:
    index = year * 12 + (month - 1) + delta
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def month(year: int, month_number: int, events: list[Event], today: date) -> dict:
    by_day: dict[str, list[Event]] = {}
    for event in sorted(events, key=lambda e: (e.kind != "due", e.loan["item_title"])):
        by_day.setdefault(event.on, []).append(event)

    weeks = [
        [Day(d, d.month == month_number, d == today, by_day.get(d.isoformat(), [])) for d in week]
        for week in calendar.Calendar(firstweekday=calendar.MONDAY).monthdatescalendar(year, month_number)
    ]
    return {
        "title": date(year, month_number, 1).strftime("%B %Y"),
        "weeks": weeks,
        "weekdays": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
        "prev": shift(year, month_number, -1),
        "next": shift(year, month_number, 1),
        "is_current": (year, month_number) == (today.year, today.month),
    }


def agenda(events: list[Event], today: date, limit: int = AGENDA_LENGTH) -> list[Event]:
    """Overdue returns first, then everything from today on, soonest first."""
    overdue = [e for e in events if e.overdue]
    upcoming = sorted((e for e in events if e.on >= today.isoformat() and not e.overdue),
                      key=lambda e: (e.on, e.kind != "due"))
    return (sorted(overdue, key=lambda e: e.on) + upcoming)[:limit]
