"""Small, reusable input validators used by all services."""

import re
from datetime import date

from ..errors import ValidationError

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def require_text(value, field: str, max_len: int = 200, min_len: int = 1) -> str:
    text = (value or "").strip()
    if len(text) < min_len:
        raise ValidationError(f"{field} is required." if min_len == 1
                              else f"{field} must be at least {min_len} characters.")
    if len(text) > max_len:
        raise ValidationError(f"{field} must be at most {max_len} characters.")
    return text


def optional_text(value, field: str, max_len: int = 1000) -> str:
    text = (value or "").strip()
    if len(text) > max_len:
        raise ValidationError(f"{field} must be at most {max_len} characters.")
    return text


def require_choice(value, field: str, choices) -> str:
    if value not in choices:
        raise ValidationError(f"Please choose a valid {field.lower()}.")
    return value


def require_int(value, field: str, low: int, high: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ValidationError(f"{field} must be a whole number.") from None
    if not low <= number <= high:
        raise ValidationError(f"{field} must be between {low} and {high}.")
    return number


def require_date(value, field: str) -> date:
    try:
        return date.fromisoformat((value or "").strip())
    except ValueError:
        raise ValidationError(f"{field} must be a valid date (YYYY-MM-DD).") from None


def require_email(value) -> str:
    email = (value or "").strip().lower()
    if not EMAIL_RE.match(email) or len(email) > 254:
        raise ValidationError("Please enter a valid email address.")
    return email
