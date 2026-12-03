from datetime import timedelta

import pytest

from app.errors import (ConflictError, InvalidTransitionError, NotFoundError,
                        PermissionDeniedError, ValidationError)
from conftest import TODAY, iso


def dates(start_offset: int, length: int = 2) -> dict:
    start = TODAY + timedelta(days=start_offset)
    return {"start_date": iso(start), "end_date": iso(start + timedelta(days=length - 1))}


def status_of(svc, request_id):
    return svc.borrow.requests.get(request_id)["status"]


# ---- creating requests -------------------------------------------------

def test_request_creates_pending_and_notifies_owner(svc, users, item_id):
    rid = svc.borrow.request_item(users["borrower"], item_id, {**dates(1), "message": "exam"})
    assert status_of(svc, rid) == "PENDING"
    notes = svc.notifications.for_user(users["owner"])
    assert len(notes) == 1 and "Ben Borrower wants to borrow" in notes[0]["message"]


def test_cannot_borrow_own_item(svc, users, item_id):
    with pytest.raises(ValidationError, match="own item"):
        svc.borrow.request_item(users["owner"], item_id, dates(1))


@pytest.mark.parametrize("form, message", [
    (dates(-1), "past"),
    ({"start_date": iso(TODAY + timedelta(days=3)), "end_date": iso(TODAY + timedelta(days=2))}, "on or after"),
    (dates(1, length=6), "at most 5 day"),               # item max_days = 5
    (dates(91), "in advance"),
    ({"start_date": "not-a-date", "end_date": iso(TODAY)}, "valid date"),
    ({"start_date": "", "end_date": ""}, "valid date"),
])
def test_invalid_dates_rejected(svc, users, item_id, form, message):
    with pytest.raises(ValidationError, match=message):
        svc.borrow.request_item(users["borrower"], item_id, form)


def test_same_day_loan_is_allowed(svc, users, item_id):
    rid = svc.borrow.request_item(users["borrower"], item_id, dates(0, length=1))
    assert status_of(svc, rid) == "PENDING"


def test_duplicate_pending_request_blocked(svc, users, item_id):
    svc.borrow.request_item(users["borrower"], item_id, dates(1))
    with pytest.raises(ConflictError, match="pending"):
        svc.borrow.request_item(users["borrower"], item_id, dates(10))


def test_request_overlapping_an_approved_booking_blocked(svc, users, item_id):
    rid = svc.borrow.request_item(users["borrower"], item_id, dates(1, 3))     # days 1-3
    svc.borrow.perform(rid, users["owner"], "approve")
    with pytest.raises(ConflictError, match="already booked"):
        svc.borrow.request_item(users["other"], item_id, dates(3, 2))         # days 3-4 overlap on day 3
    # Adjacent range (day 4 onwards) is fine.
    assert svc.borrow.request_item(users["other"], item_id, dates(4, 2))


def test_overdue_item_stays_blocked_until_returned(svc, users, item_id, clock):
    rid = svc.borrow.request_item(users["borrower"], item_id, dates(1, 2))   # due day 2
    svc.borrow.perform(rid, users["owner"], "approve")
    svc.borrow.perform(rid, users["owner"], "handover")
    clock.today = TODAY + timedelta(days=6)                                # now 4 days overdue

    today_only = {"start_date": iso(clock.today), "end_date": iso(clock.today)}
    with pytest.raises(ConflictError):
        svc.borrow.request_item(users["other"], item_id, today_only)
    with pytest.raises(ConflictError):
        svc.items.set_active(item_id, users["owner"], False)
    bookings = svc.items.upcoming_bookings(item_id)
    assert len(bookings) == 1 and bookings[0]["is_overdue"] is True

    svc.borrow.perform(rid, users["owner"], "return")
    assert svc.borrow.request_item(users["other"], item_id, today_only)


def test_unlisted_or_missing_item_cannot_be_requested(svc, users, item_id):
    svc.items.set_active(item_id, users["owner"], False)
    with pytest.raises(NotFoundError):
        svc.borrow.request_item(users["borrower"], item_id, dates(1))
    with pytest.raises(NotFoundError):
        svc.borrow.request_item(users["borrower"], 999, dates(1))


# ---- lifecycle -----------------------------------------------------------

def test_full_happy_path(svc, users, item_id, clock):
    rid = svc.borrow.request_item(users["borrower"], item_id, dates(1, 3))
    svc.borrow.perform(rid, users["owner"], "approve")
    svc.borrow.perform(rid, users["owner"], "handover")
    assert svc.items.get(item_id)["is_lent_out"] == 1

    clock.today = TODAY + timedelta(days=3)
    returned = svc.borrow.perform(rid, users["owner"], "return")
    assert returned["status"] == "RETURNED" and returned["returned_on"] == iso(clock.today)
    assert svc.items.get(item_id)["is_lent_out"] == 0

    borrower_msgs = [n["message"] for n in svc.notifications.for_user(users["borrower"])]
    assert any("approved" in m for m in borrower_msgs)
    assert any("Please return it by" in m for m in borrower_msgs)
    assert any("confirmed" in m for m in borrower_msgs)


def test_approving_auto_rejects_overlapping_pending_requests(svc, users, item_id):
    first = svc.borrow.request_item(users["borrower"], item_id, dates(1, 3))
    clash = svc.borrow.request_item(users["other"], item_id, dates(2, 2))
    svc.borrow.perform(first, users["owner"], "approve")
    assert status_of(svc, clash) == "REJECTED"
    msgs = [n["message"] for n in svc.notifications.for_user(users["other"])]
    assert any("booked by someone else" in m for m in msgs)


def test_cannot_approve_after_start_date_passed(svc, users, item_id, clock):
    rid = svc.borrow.request_item(users["borrower"], item_id, dates(1))
    clock.today = TODAY + timedelta(days=2)
    with pytest.raises(ValidationError, match="already passed"):
        svc.borrow.perform(rid, users["owner"], "approve")


def test_third_party_cannot_act(svc, users, item_id):
    rid = svc.borrow.request_item(users["borrower"], item_id, dates(1))
    with pytest.raises(PermissionDeniedError):
        svc.borrow.perform(rid, users["other"], "approve")


def test_borrower_cannot_approve_own_request(svc, users, item_id):
    rid = svc.borrow.request_item(users["borrower"], item_id, dates(1))
    with pytest.raises(PermissionDeniedError):
        svc.borrow.perform(rid, users["borrower"], "approve")


def test_cancel_notifies_the_other_party(svc, users, item_id):
    rid = svc.borrow.request_item(users["borrower"], item_id, dates(1))
    svc.borrow.perform(rid, users["owner"], "approve")
    svc.borrow.perform(rid, users["owner"], "cancel")
    assert status_of(svc, rid) == "CANCELLED"
    assert "cancelled" in svc.notifications.for_user(users["borrower"])[0]["message"]


def test_actions_on_final_state_fail(svc, users, item_id):
    rid = svc.borrow.request_item(users["borrower"], item_id, dates(1))
    svc.borrow.perform(rid, users["owner"], "reject")
    with pytest.raises(InvalidTransitionError):
        svc.borrow.perform(rid, users["owner"], "approve")


def test_unknown_action_and_missing_request(svc, users, item_id):
    rid = svc.borrow.request_item(users["borrower"], item_id, dates(1))
    with pytest.raises(ValidationError):
        svc.borrow.perform(rid, users["owner"], "explode")
    with pytest.raises(NotFoundError):
        svc.borrow.perform(12345, users["owner"], "approve")


def test_stale_status_update_is_refused(svc, users, item_id):
    """Optimistic locking: a second actor working from an old status loses."""
    rid = svc.borrow.request_item(users["borrower"], item_id, dates(1))
    assert svc.borrow.requests.update_status(rid, "PENDING", "APPROVED") is True
    assert svc.borrow.requests.update_status(rid, "PENDING", "REJECTED") is False


def test_dashboard_marks_overdue_and_reviewable(svc, users, item_id, clock):
    rid = svc.borrow.request_item(users["borrower"], item_id, dates(1, 2))
    svc.borrow.perform(rid, users["owner"], "approve")
    svc.borrow.perform(rid, users["owner"], "handover")
    clock.today = TODAY + timedelta(days=5)                 # due on day 2

    owner_view = svc.borrow.dashboard(users["owner"])["incoming"][0]
    assert owner_view["is_overdue"] is True
    assert owner_view["actions"] == ["return"]

    svc.borrow.perform(rid, users["owner"], "return")
    borrower_view = svc.borrow.dashboard(users["borrower"])["outgoing"][0]
    assert borrower_view["can_review"] is True and borrower_view["is_overdue"] is False
    assert svc.users.stats(users["borrower"])["late_returns"] == 1
