"""Observers that react to borrow events."""

from .events import BorrowEvent
from .repositories import NotificationRepository


class NotificationListener:
    """Turns borrow events into in-app notifications for the *other* party."""

    def __init__(self, notifications: NotificationRepository):
        self.notifications = notifications

    def handle(self, event: BorrowEvent) -> None:
        r = event.request
        item = r["item_title"]
        dates = f"{r['start_date']} to {r['end_date']}"
        owner, borrower = r["owner_id"], r["borrower_id"]

        if event.name == "requested":
            self._notify(owner, f"{r['borrower_name']} wants to borrow '{item}' ({dates}).")
        elif event.name == "approve":
            self._notify(borrower, f"{r['owner_name']} approved your request for '{item}' ({dates}). "
                                   f"Contact them to arrange pickup.")
        elif event.name == "reject":
            reason = event.extra.get("reason", "")
            self._notify(borrower, f"Your request for '{item}' ({dates}) was declined. {reason}".strip())
        elif event.name == "cancel":
            other = owner if event.actor_id == borrower else borrower
            self._notify(other, f"The booking for '{item}' ({dates}) was cancelled.")
        elif event.name == "handover":
            self._notify(borrower, f"You now have '{item}'. Please return it by {r['end_date']}.")
        elif event.name == "return":
            self._notify(borrower, f"{r['owner_name']} confirmed '{item}' was returned. "
                                   f"Thanks for sharing - leave a review!")

    def _notify(self, user_id: int, message: str) -> None:
        self.notifications.create(user_id, message, link="/requests")
