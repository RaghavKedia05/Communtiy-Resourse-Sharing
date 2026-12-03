"""Observers that react to borrow events."""

from .events import BorrowEvent
from .formatting import nice_date
from .repositories import NotificationRepository

LENDING, BORROWING = "/requests?tab=incoming", "/requests?tab=outgoing"


class NotificationListener:
    """Turns borrow events into in-app notifications for the *other* party."""

    def __init__(self, notifications: NotificationRepository):
        self.notifications = notifications

    def handle(self, event: BorrowEvent) -> None:
        r = event.request
        item = r["item_title"]
        dates = f"{r['start_date']} to {r['end_date']}"
        owner, borrower = r["owner_id"], r["borrower_id"]
        self._owner = owner

        if event.name == "requested":
            self._notify(owner, f"{r['borrower_name']} wants to borrow '{item}' ({dates}).")
        elif event.name == "approve":
            self._notify(borrower, f"{r['owner_name']} approved your request for '{item}' ({dates}). "
                                   f"Contact them to arrange pickup, and show your handover code "
                                   f"{r['handover_code']} when you meet.")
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
        elif event.name == "request_extension":
            until = event.extra["until"]
            note = event.extra.get("note")
            self._notify(owner, f"{r['borrower_name']} asks to keep '{item}' until {nice_date(until)} "
                                f"(now due {nice_date(r['end_date'])})."
                                + (f' "{note}"' if note else ""))
        elif event.name == "approve_extension":
            self._notify(borrower, f"{r['owner_name']} said yes: you can keep '{item}' "
                                   f"until {nice_date(r['end_date'])}.")
        elif event.name == "decline_extension":
            self._notify(borrower, f"{r['owner_name']} can't lend '{item}' for longer. "
                                   f"Please return it by {nice_date(r['end_date'])}.")
        elif event.name == "new_handover_code":
            self._notify(borrower, f"Several wrong handover codes were entered for '{item}', so you have "
                                   f"a new code: {r['handover_code']}. Only share it when you meet {r['owner_name']}.")
        elif event.name == "report_return":
            early = event.extra.get("days_early", 0)
            when = f" ({early} day{'s' if early != 1 else ''} early)" if early else ""
            self._notify(owner, f"{r['borrower_name']} says they returned '{item}'{when}. "
                                f"Tap “Confirm returned” once you have it.")

    def _notify(self, user_id: int, message: str) -> None:
        owner_side = user_id == self._owner
        self.notifications.create(user_id, message, link=LENDING if owner_side else BORROWING)
