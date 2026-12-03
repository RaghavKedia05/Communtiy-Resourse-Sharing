"""Borrowing workflow: request -> approve -> hand over -> return."""

from datetime import timedelta

from ..errors import (ConflictError, InvalidTransitionError, NotFoundError,
                      PermissionDeniedError, ValidationError)
from ..events import BorrowEvent, EventBus
from ..models import BLOCKING_STATUSES, RequestAction, RequestStatus, Role
from ..repositories import BorrowRequestRepository, ItemRepository, ReviewRepository
from ..state_machine import BorrowStateMachine
from .validation import optional_text, require_date

MAX_DAYS_AHEAD = 90


class BorrowService:
    def __init__(self, conn, items: ItemRepository, requests: BorrowRequestRepository,
                 reviews: ReviewRepository, bus: EventBus, clock):
        self.conn = conn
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
    def perform(self, request_id: int, actor_id: int, action: str) -> dict:
        req = self.requests.get(request_id)
        if not req:
            raise NotFoundError("Request not found.")
        try:
            action = RequestAction(action)
        except ValueError:
            raise ValidationError("Unknown action.") from None

        role = self._role_of(req, actor_id)
        current = RequestStatus(req["status"])
        target = BorrowStateMachine.next_status(current, action, role)
        today = self.clock().isoformat()

        if action is RequestAction.APPROVE:
            self._check_can_approve(req, today)

        with self.conn.transaction():
            returned_on = today if action is RequestAction.RETURN else None
            if not self.requests.update_status(request_id, current.value, target.value, returned_on):
                raise InvalidTransitionError("This request was just updated by someone else. "
                                             "Please refresh and try again.")
            updated = self.requests.get(request_id)
            self.bus.publish(BorrowEvent(action.value, updated, actor_id))
            if action is RequestAction.APPROVE:
                self._auto_reject_conflicts(updated, actor_id)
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
    def awaiting_owner_count(self, user_id: int) -> int:
        return self.requests.count_awaiting_owner(user_id)

    def dashboard(self, user_id: int) -> dict:
        reviewed = self.reviews.reviewed_request_ids(user_id)
        return {
            "incoming": [self._annotate(r, Role.OWNER, reviewed) for r in self.requests.incoming(user_id)],
            "outgoing": [self._annotate(r, Role.BORROWER, reviewed) for r in self.requests.outgoing(user_id)],
        }

    def _annotate(self, req: dict, role: Role, reviewed: set) -> dict:
        req["actions"] = [a.value for a in BorrowStateMachine.available_actions(req["status"], role)]
        req["is_overdue"] = (req["status"] == RequestStatus.BORROWED.value
                             and req["end_date"] < self.clock().isoformat())
        req["can_review"] = req["status"] == RequestStatus.RETURNED.value and req["id"] not in reviewed
        return req
