"""'Free from 8 Dec': when can an item next be borrowed? (pure function)"""

from datetime import date, timedelta


def next_free(bookings: list[dict], today: date) -> dict:
    """Walk the approved / out loans from today on; the first gap is the next free day.

    Returns {"free_from": ISO date or None (free today), "awaiting_return": bool}.
    An overdue item has no known free date: it is free once it comes back.
    """
    free = today
    for booking in sorted(bookings, key=lambda b: b["start_date"]):
        if date.fromisoformat(booking["start_date"]) > free:
            break                                       # a gap: free before this booking
        end = date.fromisoformat(booking["end_date"])
        if booking["status"] == "BORROWED" and end < today:
            return {"free_from": None, "awaiting_return": True}
        free = max(free, end + timedelta(days=1))
    return {"free_from": None if free == today else free.isoformat(), "awaiting_return": False}
