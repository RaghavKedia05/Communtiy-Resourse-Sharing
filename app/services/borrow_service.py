"""Borrowing workflow: request -> approve -> hand over -> return.

Plus, during a loan: asking for more time (owner approves or declines) and
telling the owner it was given back early.
"""

import secrets
from datetime import date, timedelta

from ..errors import (ConflictError, InvalidTransitionError, NotFoundError,
                      PermissionDeniedError, ValidationError)
from ..events import BorrowEvent, EventBus
from .. import calendar_view
from ..formatting import nice_date
from ..models import BLOCKING_STATUSES, MAX_LOAN_DAYS, RequestAction, RequestStatus, Role
from ..repositories import BorrowRequestRepository, ItemRepository, ReviewRepository
from ..state_machine import BorrowStateMachine
from .validation import optional_text, require_date

MAX_DAYS_AHEAD = 90
WRONG_CODES_BEFORE_NEW_CODE = 5


class BorrowService:
    def __init__(self, conn, items: ItemRepository, requests: BorrowRequestRepository,
                 reviews: ReviewRepository, bus: EventBus, clock, users=None):
        self.conn = conn
        self.users = users
        self.items = items
        self.requests = requests
        self.reviews = reviews
        self.bus = bus
        self.clock = clock

    # ---- create --------------------------------------------------------
    def request_item(self, borrower_id: int, item_id: int, form) -> int:
        item = self.items.get(item_id)
        if not item or not item["is_active"]:
            raise NotFoundError("This item is not available for borrowing.")
        if item["owner_id"] == borrower_id:
            raise ValidationError("You cannot borrow your own item.")

        start = require_date(form.get("start_date"), "Start date")
        end = require_date(form.get("end_date"), "End date")
        message = optional_text(form.get("message"), "Message", max_len=500)
        self._validate_dates(start, end, item["max_days"])

        if self.requests.has_pending(item_id, borrower_id):
            raise ConflictError("You already have a pending request for this item.")
        if self.requests.find_overlapping(item_id, start.isoformat(), end.isoformat(),
                                          BLOCKING_STATUSES, self.clock().isoformat()):
            raise ConflictError("The item is already booked for some of those dates. "
                                "Check the booked dates and pick another range.")

        with self.conn.transaction():
            request_id = self.requests.create(item_id, borrower_id, start.isoformat(), end.isoformat(),
                                              message, RequestStatus.PENDING.value)
            self.bus.publish(BorrowEvent("requested", self.requests.get(request_id), borrower_id))
        return request_id

    def _validate_dates(self, start, end, max_days: int) -> None:
        today = self.clock()
        if start < today:
            raise ValidationError("Start date cannot be in the past.")
        if start > today + timedelta(days=MAX_DAYS_AHEAD):
            raise ValidationError(f"You can book at most {MAX_DAYS_AHEAD} days in advance.")
        if end < start:
            raise ValidationError("End date must be on or after the start date.")
        if (end - start).days + 1 > max_days:
            raise ValidationError(f"The owner lends this item for at most {max_days} day(s).")

    # ---- lifecycle -----------------------------------------------------
    def perform(self, request_id: int, actor_id: int, action: str, form=None) -> dict:
        req = self.requests.get(request_id)
        if not req:
            raise NotFoundError("Request not found.")
        try:
            action = RequestAction(action)
        except ValueError:
            raise ValidationError("Unknown action.") from None

        role = self._role_of(req, actor_id)
        current = RequestStatus(req["status"])
        target = BorrowStateMachine.next_status(current, action, role)   # checks state + role
        today = self.clock().isoformat()

        if action is RequestAction.REQUEST_EXTENSION:
            return self._request_extension(req, actor_id, form or {})
        if action in (RequestAction.APPROVE_EXTENSION, RequestAction.DECLINE_EXTENSION):
            return self._answer_extension(req, actor_id, action)
        if action is RequestAction.REPORT_RETURN:
            return self._report_return(req, actor_id)

        if action is RequestAction.APPROVE:
            self._check_can_approve(req, today)
        if action is RequestAction.HANDOVER:
            self._check_handover_code(req, (form or {}).get("code"))

        with self.conn.transaction():
            returned_on = today if action is RequestAction.RETURN else None
            if not self.requests.update_status(request_id, current.value, target.value, returned_on):
                raise InvalidTransitionError("This request was just updated by someone else. "
                                             "Please refresh and try again.")
            updated = self.requests.get(request_id)
            self.bus.publish(BorrowEvent(action.value, updated, actor_id))
            if action is RequestAction.APPROVE:
                # The borrower shows this code at pickup; the owner can only mark the
                # item handed over by typing it, so it proves both people met.
                self.requests.set_handover_code(request_id, f"{secrets.randbelow(10_000):04d}")
                updated = self.requests.get(request_id)
                self._auto_reject_conflicts(updated, actor_id)
        return updated

    def _check_handover_code(self, req: dict, code) -> None:
        expected = req["handover_code"]
        if not expected:                       # loans approved before codes existed
            return
        code = (code or "").strip()
        if not code:
            raise ValidationError(f"Enter the 4-digit code {req['borrower_name'].split()[0]} sees "
                                  "on their Requests page.")
        if secrets.compare_digest(code, expected):
            return
        with self.conn.transaction():
            wrong = self.requests.count_wrong_code(req["id"])
            if wrong >= WRONG_CODES_BEFORE_NEW_CODE:
                # Guessing gets noticed: a new code is issued and the borrower is told.
                self.requests.set_handover_code(req["id"], f"{secrets.randbelow(10_000):04d}")
                self.bus.publish(BorrowEvent("new_handover_code", self.requests.get(req["id"]), req["owner_id"]))
        if wrong >= WRONG_CODES_BEFORE_NEW_CODE:
            raise ValidationError("Too many wrong codes, so a new code was created. "
                                  f"Ask {req['borrower_name'].split()[0]} for the new one.")
        raise ValidationError("That code doesn't match. Ask the borrower to check it on their Requests page.")

    # ---- during a loan ------------------------------------------------
    def _request_extension(self, req: dict, actor_id: int, form) -> dict:
        if req["extension_until"]:
            raise ConflictError("You've already asked for more time. Wait for the owner's answer.")
        new_end = require_date(form.get("new_end_date"), "New return date")
        note = optional_text(form.get("note"), "Message", max_len=300)
        current_end = date.fromisoformat(req["end_date"])
        if new_end <= current_end:
            raise ValidationError(f"Pick a date after the current return date ({nice_date(req['end_date'])}).")
        if new_end < self.clock():
            raise ValidationError("The new return date can't be in the past.")
        if (new_end - date.fromisoformat(req["start_date"])).days + 1 > MAX_LOAN_DAYS:
            raise ValidationError(f"A loan can last at most {MAX_LOAN_DAYS} days in total.")
        self._check_free_until(req, new_end)

        with self.conn.transaction():
            if not self.requests.ask_for_extension(req["id"], req["status"], new_end.isoformat(), note):
                raise InvalidTransitionError("This loan was just updated. Please refresh and try again.")
            updated = self.requests.get(req["id"])
            self.bus.publish(BorrowEvent(RequestAction.REQUEST_EXTENSION.value, updated, actor_id,
                                         extra={"until": new_end.isoformat(), "note": note}))
        return updated

    def _answer_extension(self, req: dict, actor_id: int, action: RequestAction) -> dict:
        until = req["extension_until"]
        if not until:
            raise InvalidTransitionError("There is no open request for more time on this loan.")
        approve = action is RequestAction.APPROVE_EXTENSION
        if approve:
            self._check_free_until(req, date.fromisoformat(until), owner_view=True)

        with self.conn.transaction():
            if not self.requests.answer_extension(req["id"], req["status"], until, approve):
                raise InvalidTransitionError("This loan was just updated. Please refresh and try again.")
            updated = self.requests.get(req["id"])
            self.bus.publish(BorrowEvent(action.value, updated, actor_id, extra={"until": until}))
            if approve:
                self._auto_reject_conflicts(updated, actor_id)   # the new days are now taken
        return updated

    def _check_free_until(self, req: dict, new_end, owner_view: bool = False) -> None:
        """The extra days must not clash with someone else's booking."""
        first_extra_day = date.fromisoformat(req["end_date"]) + timedelta(days=1)
        clashes = self.requests.find_overlapping(
            req["item_id"], first_extra_day.isoformat(), new_end.isoformat(),
            BLOCKING_STATUSES, self.clock().isoformat(), exclude_id=req["id"])
        if clashes:
            next_booking = min(c["start_date"] for c in clashes)
            last_free = date.fromisoformat(next_booking) - timedelta(days=1)
            if owner_view:
                raise ConflictError(f"Someone else has booked this item from {nice_date(next_booking)}, "
                                    "so this can't be approved. Decline it instead.")
            hint = (f" You can ask for up to {nice_date(last_free.isoformat())}."
                    if last_free > date.fromisoformat(req["end_date"]) else "")
            raise ConflictError(f"Someone else has booked this item from {nice_date(next_booking)}.{hint}")

    def _report_return(self, req: dict, actor_id: int) -> dict:
        if req["return_reported_on"]:
            raise ConflictError("You've already told the owner. They'll confirm once they have it.")
        today = self.clock()
        with self.conn.transaction():
            if not self.requests.report_return(req["id"], today.isoformat()):
                raise InvalidTransitionError("This loan was just updated. Please refresh and try again.")
            updated = self.requests.get(req["id"])
            days_early = (date.fromisoformat(req["end_date"]) - today).days
            self.bus.publish(BorrowEvent(RequestAction.REPORT_RETURN.value, updated, actor_id,
                                         extra={"days_early": max(days_early, 0)}))
        return updated

    def _check_can_approve(self, req: dict, today: str) -> None:
        if req["start_date"] < today:
            raise ValidationError("The requested start date has already passed. "
                                  "Decline it and ask the borrower for new dates.")
        if self.requests.find_overlapping(req["item_id"], req["start_date"], req["end_date"],
                                          BLOCKING_STATUSES, today, exclude_id=req["id"]):
            raise ConflictError("These dates overlap an existing booking for this item.")

    def _auto_reject_conflicts(self, approved: dict, actor_id: int) -> None:
        """Once dates are taken, other pending requests for them can never succeed."""
        clashes = self.requests.find_overlapping(
            approved["item_id"], approved["start_date"], approved["end_date"],
            (RequestStatus.PENDING.value,), self.clock().isoformat(), exclude_id=approved["id"])
        for clash in clashes:
            if self.requests.update_status(clash["id"], RequestStatus.PENDING.value,
                                           RequestStatus.REJECTED.value):
                self.bus.publish(BorrowEvent(
                    RequestAction.REJECT.value, self.requests.get(clash["id"]), actor_id,
                    extra={"reason": "Those dates were booked by someone else."}))

    @staticmethod
    def _role_of(req: dict, user_id: int) -> Role:
        if user_id == req["owner_id"]:
            return Role.OWNER
        if user_id == req["borrower_id"]:
            return Role.BORROWER
        raise PermissionDeniedError("You are not part of this request.")

    # ---- read models for the UI -----------------------------------------
    def dashboard(self, user_id: int) -> dict:
        reviewed = self.reviews.reviewed_request_ids(user_id)
        incoming = [self._annotate(r, Role.OWNER, reviewed) for r in self.requests.incoming(user_id)]
        # Owners deciding on a request see the borrower's track record.
        waiting = {r["borrower_id"] for r in incoming if r["status"] == RequestStatus.PENDING.value}
        trust = self.users.trust_for(sorted(waiting)) if waiting else {}
        for r in incoming:
            r["borrower_trust"] = trust.get(r["borrower_id"])
        return {
            "incoming": incoming,
            "outgoing": [self._annotate(r, Role.BORROWER, reviewed) for r in self.requests.outgoing(user_id)],
        }

    def _annotate(self, req: dict, role: Role, reviewed: set) -> dict:
        today = self.clock()
        end = date.fromisoformat(req["end_date"])
        req["role"] = role.value
        req["actions"] = [a.value for a in BorrowStateMachine.available_actions(req["status"], role)
                          if self._applies(a, req)]
        req["is_overdue"] = req["status"] == RequestStatus.BORROWED.value and end < today
        req["days_left"] = (end - today).days                  # negative when overdue
        req["can_review"] = req["status"] == RequestStatus.RETURNED.value and req["id"] not in reviewed
        req["days_early"] = ((end - date.fromisoformat(req["returned_on"])).days
                             if req["status"] == RequestStatus.RETURNED.value and req["returned_on"] else 0)
        req["extension_days"] = ((date.fromisoformat(req["extension_until"]) - end).days
                                 if req["extension_until"] else 0)
        # Limits for the "Need it longer?" date picker.
        req["extend_min"] = max(end + timedelta(days=1), today).isoformat()
        req["extend_max"] = (date.fromisoformat(req["start_date"])
                             + timedelta(days=MAX_LOAN_DAYS - 1)).isoformat()
        return req

    @staticmethod
    def _applies(action: RequestAction, req: dict) -> bool:
        """Hide buttons that the state allows but this particular loan doesn't need."""
        if action is RequestAction.REPORT_RETURN:
            return not req["return_reported_on"]
        if action is RequestAction.REQUEST_EXTENSION:
            return not req["extension_until"]
        if action in (RequestAction.APPROVE_EXTENSION, RequestAction.DECLINE_EXTENSION):
            return bool(req["extension_until"])
        return True

    def overview(self, user_id: int, month: str | None = None) -> dict:
        """Everything lent and borrowed right now, plus a month calendar of deadlines."""
        today = self.clock()
        lent, borrowed, events = [], [], []
        for r in self.requests.active_for_user(user_id):
            role = Role.OWNER if r["owner_id"] == user_id else Role.BORROWER
            self._annotate(r, role, set())
            (lent if role is Role.OWNER else borrowed).append(r)
            if r["status"] == RequestStatus.APPROVED.value:
                events.append(calendar_view.Event(r["start_date"], "pickup", r))
            events.append(calendar_view.Event(r["end_date"], "due", r))

        year, mon = calendar_view.parse_month(month, today)
        impact = self.users.get_with_stats(user_id) if self.users else None
        return {
            "money_saved": impact["money_saved"] if impact else 0,
            "money_saved_for_others": impact["money_saved_for_others"] if impact else 0,
            "lent": lent,
            "borrowed": borrowed,
            "counts": {
                "lent_out": sum(r["status"] == "BORROWED" for r in lent),
                "borrowed": sum(r["status"] == "BORROWED" for r in borrowed),
                "upcoming": sum(r["status"] == "APPROVED" for r in lent + borrowed),
                "overdue": sum(r["is_overdue"] for r in lent + borrowed),
            },
            "calendar": calendar_view.month(year, mon, events, today),
            "agenda": calendar_view.agenda(events, today),
        }
