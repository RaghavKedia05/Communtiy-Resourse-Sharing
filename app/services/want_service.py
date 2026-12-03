"""The "I need this" board: post what you need; neighbours offer to lend it.

It covers demand that the item catalogue can't: when nothing suitable is listed,
someone can still say "I need a tripod by Friday", and anyone who owns one can
answer, optionally pointing at their listing so the normal borrow flow takes over.
"""

from datetime import timedelta

from ..errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from ..models import CATEGORIES
from .validation import optional_text, require_choice, require_date, require_text

MAX_NEEDED_BY_DAYS = 90


class WantService:
    def __init__(self, conn, wants, items, notifications, clock):
        self.conn = conn
        self.wants = wants
        self.items = items
        self.notifications = notifications
        self.clock = clock

    def post(self, user_id: int, form) -> int:
        title = require_text(form.get("title"), "What you need", max_len=100, min_len=3)
        details = optional_text(form.get("details"), "Details", max_len=500)
        category = require_choice(form.get("category"), "Category", CATEGORIES)
        needed_by = None
        if (form.get("needed_by") or "").strip():
            needed = require_date(form.get("needed_by"), "Needed by")
            if needed < self.clock():
                raise ValidationError("'Needed by' can't be in the past.")
            if needed > self.clock() + timedelta(days=MAX_NEEDED_BY_DAYS):
                raise ValidationError(f"'Needed by' must be within {MAX_NEEDED_BY_DAYS} days.")
            needed_by = needed.isoformat()
        with self.conn.transaction():
            return self.wants.create(user_id, title, details, category, needed_by)

    def board(self, category: str = "") -> list[dict]:
        return self.wants.open_wants(category if category in CATEGORIES else "")

    def detail(self, want_id: int, viewer_id: int | None) -> dict:
        want = self.wants.get(want_id)
        if not want:
            raise NotFoundError("That post doesn't exist.")
        is_owner = viewer_id == want["user_id"]
        return {
            "want": want,
            "is_owner": is_owner,
            # Only the person who asked sees who offered (with their email to reply).
            "offers": self.wants.offers(want_id) if is_owner else [],
            "already_offered": bool(viewer_id) and self.wants.has_offered(want_id, viewer_id),
            "my_items": self.items.by_owner(viewer_id) if viewer_id and not is_owner else [],
        }

    def offer(self, want_id: int, user_id: int, form) -> None:
        want = self.wants.get(want_id)
        if not want or not want["is_open"]:
            raise NotFoundError("This post is closed or no longer exists.")
        if want["user_id"] == user_id:
            raise ValidationError("You can't offer on your own post.")
        if self.wants.has_offered(want_id, user_id):
            raise ConflictError("You've already offered to help with this.")
        message = optional_text(form.get("message"), "Message", max_len=300)
        item_id = None
        if (form.get("item_id") or "").strip():
            item = self.items.get(int(form.get("item_id")) if form.get("item_id").isdigit() else -1)
            if not item or item["owner_id"] != user_id:
                raise ValidationError("Pick one of your own items, or leave it empty.")
            item_id = item["id"]
        with self.conn.transaction():
            self.wants.add_offer(want_id, user_id, item_id, message)
            self.notifications.create(
                want["user_id"], f"Someone can help with '{want['title']}'. Open your post to see who.",
                link=f"/wants/{want_id}")

    def close(self, want_id: int, user_id: int) -> None:
        want = self.wants.get(want_id)
        if not want:
            raise NotFoundError("That post doesn't exist.")
        if want["user_id"] != user_id:
            raise PermissionDeniedError("Only the person who posted this can close it.")
        with self.conn.transaction():
            self.wants.close(want_id)
