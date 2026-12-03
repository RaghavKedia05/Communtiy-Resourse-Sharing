"""Small display helpers registered as Jinja filters (presentation only)."""

from datetime import date, datetime, timezone


def nice_date(value: str) -> str:
    """'2026-12-04' -> 'Fri, 4 Dec' (adds the year only when it isn't this year)."""
    try:
        d = date.fromisoformat(value[:10])
    except (TypeError, ValueError):
        return value or ""
    label = f"{d.strftime('%a')}, {d.day} {d.strftime('%b')}"
    return label if d.year == date.today().year else f"{label} {d.year}"


def month_abbr(value: str) -> str:
    """'2026-12-04' -> 'Dec'."""
    try:
        return date.fromisoformat(value[:10]).strftime("%b")
    except (TypeError, ValueError):
        return ""


def short_date(value: str) -> str:
    """'2026-12-08' -> '8 Dec'."""
    try:
        d = date.fromisoformat(value[:10])
    except (TypeError, ValueError):
        return value or ""
    return f"{d.day} {d.strftime('%b')}" + ("" if d.year == date.today().year else f" {d.year}")


def rupees(amount) -> str:
    """12345678 -> '₹1,23,45,678' (Indian digit grouping)."""
    digits = str(int(amount or 0))
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        digits = ",".join(([head] if head else []) + groups) + "," + tail
    return f"₹{digits}"


def day_count(start: str, end: str) -> int:
    """Inclusive number of days in a loan."""
    return (date.fromisoformat(end) - date.fromisoformat(start)).days + 1


def time_ago(timestamp: str) -> str:
    """SQLite UTC timestamp -> '5 min ago', 'yesterday', '3 days ago'."""
    try:
        then = datetime.fromisoformat(timestamp).replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return timestamp or ""
    seconds = int((datetime.now(timezone.utc) - then).total_seconds())
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{seconds // 60} min ago"
    if seconds < 86400:
        hours = seconds // 3600
        return f"{hours} hour{'s' if hours > 1 else ''} ago"
    days = seconds // 86400
    if days == 1:
        return "yesterday"
    return f"{days} days ago" if days < 30 else nice_date(timestamp)


def initials(name: str) -> str:
    parts = (name or "?").split()
    return (parts[0][0] + (parts[-1][0] if len(parts) > 1 else "")).upper()


def hue(seed) -> int:
    """Stable colour hue for avatars, derived from a user id or name."""
    return (sum(ord(c) for c in str(seed)) * 47) % 360


FILTERS = {
    "nice_date": nice_date,
    "day_count": day_count,
    "month_abbr": month_abbr,
    "short_date": short_date,
    "rupees": rupees,
    "time_ago": time_ago,
    "initials": initials,
    "hue": hue,
}
