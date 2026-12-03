"""Extensions, early return, handover codes, availability, trust, impact,
the "I need this" board, the Dashboard calendar and per-tab accounts."""

import re
from datetime import date, timedelta

import pytest

from app import calendar_view
from app.availability import next_free
from app.errors import ConflictError, InvalidTransitionError, PermissionDeniedError, ValidationError
from app.formatting import rupees
from conftest import TODAY, hand_over, iso
from test_web import create_item, login, logout, register


def dates(start_offset: int, length: int = 2) -> dict:
    start = TODAY + timedelta(days=start_offset)
    return {"start_date": iso(start), "end_date": iso(start + timedelta(days=length - 1))}


def borrowed(svc, users, item_id, start=0, length=2):
    rid = svc.borrow.request_item(users["borrower"], item_id, dates(start, length))
    svc.borrow.perform(rid, users["owner"], "approve")
    hand_over(svc, rid, users["owner"])
    return rid


def extend(svc, rid, user_id, days_from_today, note=""):
    return svc.borrow.perform(rid, user_id, "request_extension",
                              {"new_end_date": iso(TODAY + timedelta(days=days_from_today)), "note": note})


# ---- asking for more time ---------------------------------------------------
def test_extension_approved_moves_the_return_date(svc, users, item_id):
    rid = borrowed(svc, users, item_id)                       # due day 1
    req = extend(svc, rid, users["borrower"], 4, "exam moved")
    assert req["extension_until"] == iso(TODAY + timedelta(days=4)) and req["end_date"] == iso(TODAY + timedelta(days=1))
    assert "approve_extension" in svc.borrow.dashboard(users["owner"])["incoming"][0]["actions"]

    req = svc.borrow.perform(rid, users["owner"], "approve_extension")
    assert req["end_date"] == iso(TODAY + timedelta(days=4)) and req["extension_until"] is None
    messages = [n["message"] for n in svc.notifications.for_user(users["borrower"])]
    assert any("said yes" in m for m in messages)


def test_extension_declined_keeps_the_date(svc, users, item_id):
    rid = borrowed(svc, users, item_id)
    extend(svc, rid, users["borrower"], 3)
    req = svc.borrow.perform(rid, users["owner"], "decline_extension")
    assert req["end_date"] == iso(TODAY + timedelta(days=1)) and req["extension_until"] is None
    # ...and the borrower may ask again.
    assert extend(svc, rid, users["borrower"], 2)["extension_until"]


@pytest.mark.parametrize("days, message", [
    (1, "after the current return date"),        # not later than now
    (-1, "after the current return date"),
    (200, "at most 180 days"),
])
def test_extension_dates_are_validated(svc, users, item_id, days, message):
    rid = borrowed(svc, users, item_id)
    with pytest.raises(ValidationError, match=message):
        extend(svc, rid, users["borrower"], days)


def test_extension_cannot_overlap_the_next_booking(svc, users, item_id):
    rid = borrowed(svc, users, item_id)                                   # days 0-1
    nxt = svc.borrow.request_item(users["other"], item_id, dates(4, 2))   # days 4-5
    svc.borrow.perform(nxt, users["owner"], "approve")
    with pytest.raises(ConflictError, match="You can ask for up to"):
        extend(svc, rid, users["borrower"], 5)
    assert extend(svc, rid, users["borrower"], 3)                         # days 2-3 are free


def test_only_one_open_extension_and_only_the_right_people(svc, users, item_id):
    rid = borrowed(svc, users, item_id)
    with pytest.raises(PermissionDeniedError):
        extend(svc, rid, users["owner"], 3)                               # owner can't ask
    extend(svc, rid, users["borrower"], 3)
    with pytest.raises(ConflictError, match="already asked"):
        extend(svc, rid, users["borrower"], 4)
    with pytest.raises(PermissionDeniedError):
        svc.borrow.perform(rid, users["borrower"], "approve_extension")   # borrower can't approve


def test_approving_an_extension_declines_clashing_pending_requests(svc, users, item_id):
    rid = borrowed(svc, users, item_id)
    extend(svc, rid, users["borrower"], 3)
    waiting = svc.borrow.request_item(users["other"], item_id, dates(3, 1))
    svc.borrow.perform(rid, users["owner"], "approve_extension")
    assert svc.borrow.requests.get(waiting)["status"] == "REJECTED"


def test_open_extension_is_dropped_when_the_item_comes_back(svc, users, item_id):
    rid = borrowed(svc, users, item_id)
    extend(svc, rid, users["borrower"], 3)
    svc.borrow.perform(rid, users["owner"], "return")
    assert svc.borrow.requests.get(rid)["extension_until"] is None


# ---- early return -------------------------------------------------------------
def test_borrower_reports_early_return_and_owner_confirms(svc, users, item_id, clock):
    rid = borrowed(svc, users, item_id, start=0, length=5)   # due day 4
    req = svc.borrow.perform(rid, users["borrower"], "report_return")
    assert req["return_reported_on"] == iso(TODAY)
    owner_msgs = [n["message"] for n in svc.notifications.for_user(users["owner"])]
    assert any("4 days early" in m for m in owner_msgs)
    with pytest.raises(ConflictError):
        svc.borrow.perform(rid, users["borrower"], "report_return")
    with pytest.raises(PermissionDeniedError):
        svc.borrow.perform(rid, users["owner"], "report_return")

    svc.borrow.perform(rid, users["owner"], "return")
    card = svc.borrow.dashboard(users["borrower"])["outgoing"][0]
    assert card["days_early"] == 4
    # The rest of the original dates are free again.
    assert svc.borrow.request_item(users["other"], item_id, dates(2, 2))


# ---- handover code ------------------------------------------------------------
def test_handover_needs_the_borrowers_code(svc, users, item_id):
    rid = svc.borrow.request_item(users["borrower"], item_id, dates(0))
    req = svc.borrow.perform(rid, users["owner"], "approve")
    assert re.fullmatch(r"\d{4}", req["handover_code"])
    with pytest.raises(ValidationError, match="Enter the 4-digit code"):
        svc.borrow.perform(rid, users["owner"], "handover")
    wrong = "0000" if req["handover_code"] != "0000" else "1111"
    with pytest.raises(ValidationError, match="doesn't match"):
        svc.borrow.perform(rid, users["owner"], "handover", {"code": wrong})
    assert svc.borrow.requests.get(rid)["status"] == "APPROVED"
    assert hand_over(svc, rid, users["owner"])["status"] == "BORROWED"


def test_repeated_wrong_codes_issue_a_new_code_and_tell_the_borrower(svc, users, item_id):
    rid = svc.borrow.request_item(users["borrower"], item_id, dates(0))
    old = svc.borrow.perform(rid, users["owner"], "approve")["handover_code"]
    wrong = "0000" if old != "0000" else "1111"
    for _ in range(4):
        with pytest.raises(ValidationError, match="doesn't match"):
            svc.borrow.perform(rid, users["owner"], "handover", {"code": wrong})
    with pytest.raises(ValidationError, match="new code"):
        svc.borrow.perform(rid, users["owner"], "handover", {"code": wrong})
    assert any("new code" in n["message"] for n in svc.notifications.for_user(users["borrower"]))


# ---- next available date --------------------------------------------------------
def booking(start, end, status="APPROVED"):
    return {"start_date": iso(TODAY + timedelta(days=start)), "end_date": iso(TODAY + timedelta(days=end)),
            "status": status}


def test_next_free_date():
    assert next_free([], TODAY) == {"free_from": None, "awaiting_return": False}
    assert next_free([booking(3, 4)], TODAY)["free_from"] is None              # free until day 3
    assert next_free([booking(0, 2, "BORROWED")], TODAY)["free_from"] == iso(TODAY + timedelta(days=3))
    # Back-to-back bookings: free after the last one.
    chain = [booking(0, 2, "BORROWED"), booking(3, 5)]
    assert next_free(chain, TODAY)["free_from"] == iso(TODAY + timedelta(days=6))
    assert next_free([booking(-5, -1, "BORROWED")], TODAY) == {"free_from": None, "awaiting_return": True}


def test_browse_cards_show_free_from(svc, users, item_id):
    borrowed(svc, users, item_id, start=0, length=3)
    card = svc.items.search()[0]
    assert card["free_from"] == iso(TODAY + timedelta(days=3))


# ---- trust & impact ---------------------------------------------------------------
def test_trust_profile_counts_on_time_and_late_returns(svc, users, item_id, clock):
    rid = borrowed(svc, users, item_id)                      # due day 1
    svc.borrow.perform(rid, users["owner"], "return")        # on time
    rid = borrowed(svc, users, item_id, start=2, length=1)   # due day 2
    clock.today = TODAY + timedelta(days=5)
    svc.borrow.perform(rid, users["owner"], "return")        # late
    stats = svc.reviews.profile(users["borrower"])["stats"]
    assert (stats["on_time_returns"], stats["late_returns"]) == (1, 1)
    assert svc.users.trust_for([users["borrower"]])[users["borrower"]]["on_time_returns"] == 1


def test_impact_counter_adds_up_estimated_prices(svc, users):
    item = svc.items.create(users["owner"], {"title": "Drill", "category": "Tools & DIY", "condition": "Good",
                                             "max_days": "3", "estimated_price": "₹6,500"})
    assert svc.items.get(item)["estimated_price"] == 6500
    borrowed(svc, users, item)
    assert svc.users.community_savings() == 6500
    stats = svc.reviews.profile(users["borrower"])["stats"]
    assert stats["money_saved"] == 6500
    assert svc.reviews.profile(users["owner"])["stats"]["money_saved_for_others"] == 6500


def test_price_validation_and_custom_loan_length(svc, users):
    base = {"title": "Tent", "category": "Sports & Outdoors", "condition": "Good"}
    with pytest.raises(ValidationError, match="must be a number"):
        svc.items.create(users["owner"], {**base, "max_days": "3", "estimated_price": "cheap"})
    assert svc.items.get(svc.items.create(users["owner"], {**base, "max_days": "45"}))["max_days"] == 45
    with pytest.raises(ValidationError, match="between 1 and 180"):
        svc.items.create(users["owner"], {**base, "max_days": "181"})


def test_rupees_use_indian_grouping():
    assert rupees(950) == "₹950"
    assert rupees(1500) == "₹1,500"
    assert rupees(12345678) == "₹1,23,45,678"


# ---- I need this board ----------------------------------------------------------------
def test_needs_board_post_offer_close(svc, users, item_id):
    want = svc.wants.post(users["borrower"], {"title": "Tripod", "category": "Electronics"})
    assert [w["id"] for w in svc.wants.board()] == [want]

    with pytest.raises(ValidationError, match="own post"):
        svc.wants.offer(want, users["borrower"], {})
    svc.wants.offer(want, users["owner"], {"item_id": str(item_id), "message": "Have one"})
    with pytest.raises(ConflictError):
        svc.wants.offer(want, users["owner"], {})
    with pytest.raises(ValidationError, match="your own items"):
        svc.wants.offer(want, users["other"], {"item_id": str(item_id)})

    # Only the person who asked sees who offered.
    assert svc.wants.detail(want, users["other"])["offers"] == []
    offers = svc.wants.detail(want, users["borrower"])["offers"]
    assert offers[0]["user_email"] == "owner@test.dev" and offers[0]["item_id"] == item_id
    assert any("can help" in n["message"] for n in svc.notifications.for_user(users["borrower"]))

    with pytest.raises(PermissionDeniedError):
        svc.wants.close(want, users["owner"])
    svc.wants.close(want, users["borrower"])
    assert svc.wants.board() == []


def test_needs_board_validates_dates(svc, users):
    with pytest.raises(ValidationError, match="past"):
        svc.wants.post(users["borrower"], {"title": "Tripod", "category": "Electronics",
                                           "needed_by": iso(TODAY - timedelta(days=1))})


# ---- Dashboard + calendar -------------------------------------------------------------------
def test_month_grid_and_navigation():
    grid = calendar_view.month(2026, 3, [], date(2026, 3, 10))
    assert grid["title"] == "March 2026" and grid["prev"] == "2026-02" and grid["next"] == "2026-04"
    assert all(len(week) == 7 for week in grid["weeks"]) and grid["weeks"][0][0].on.weekday() == 0
    assert calendar_view.shift(2026, 12, 1) == "2027-01"
    assert calendar_view.parse_month("nonsense", date(2026, 3, 10)) == (2026, 3)


def test_overview_lists_both_sides_and_places_deadlines(svc, users, item_id):
    rid = borrowed(svc, users, item_id, start=0, length=3)
    owner_view = svc.borrow.overview(users["owner"])
    assert [r["id"] for r in owner_view["lent"]] == [rid] and owner_view["borrowed"] == []
    assert owner_view["counts"]["lent_out"] == 1
    due_day = next(d for week in owner_view["calendar"]["weeks"] for d in week
                   if d.on == TODAY + timedelta(days=2))
    assert [e.kind for e in due_day.events] == ["due"]
    assert svc.borrow.overview(users["borrower"])["borrowed"][0]["id"] == rid


def test_loans_and_needs_pages_render(client):
    register(client, "Olivia", "olivia@test.dev")
    create_item(client)
    page = client.get("/dashboard").data.decode()
    assert "<h1>Dashboard</h1>" in page and "cal-grid" in page
    assert "<h1>Dashboard</h1>" in client.get("/loans").data.decode()     # old address still works
    resp = client.post("/wants", data={"title": "Tripod", "category": "Electronics"}, follow_redirects=True)
    assert "Tripod" in resp.data.decode() and "Mark as found" in resp.data.decode()


# ---- two accounts, one per tab --------------------------------------------------------------
def account_id(resp) -> int:
    return int(re.search(r"acct=(\d+)", resp.headers["Location"]).group(1))


def test_each_tab_keeps_its_own_account(client):
    register(client, "Olivia", "olivia@test.dev")
    logout(client)
    register(client, "Ben", "ben@test.dev")
    logout(client)

    olivia = account_id(client.post("/login", data={"email": "olivia@test.dev", "password": "password123"}))
    ben = account_id(client.post("/login", data={"email": "ben@test.dev", "password": "password123"}))
    assert olivia != ben

    # Same browser (same cookies), two "tabs" identified by ?acct=
    assert "Olivia" in client.get(f"/requests?acct={olivia}").data.decode()
    assert "Ben" in client.get(f"/requests?acct={ben}").data.decode()
    # Links on a tab's pages keep that tab's account.
    assert f"acct={olivia}" in client.get(f"/?acct={olivia}").data.decode()

    # Logging out of Ben leaves Olivia signed in, and Ben's tab is now logged out (never Olivia).
    client.post(f"/logout?acct={ben}")
    assert "Olivia" in client.get(f"/requests?acct={olivia}").data.decode()
    resp = client.get(f"/requests?acct={ben}")
    assert resp.status_code == 302 and "/login" in resp.headers["Location"]


def test_form_from_one_tab_never_acts_as_the_other_account(client):
    register(client, "Olivia", "olivia@test.dev")
    item = create_item(client)
    logout(client)
    register(client, "Ben", "ben@test.dev")
    olivia_id = 1
    # Ben's tab posts a request; the server uses the account named in the URL (Ben).
    resp = client.post(f"/items/{item}/request?acct=2", data=dates_from_today(1))
    assert resp.status_code == 302
    # A form naming an account that isn't signed in is treated as logged out.
    resp = client.post(f"/items/{item}/request?acct={olivia_id}", data=dates_from_today(3))
    assert resp.status_code == 302 and "/login" in resp.headers["Location"]


def dates_from_today(offset):
    start = date.today() + timedelta(days=offset)
    return {"start_date": iso(start), "end_date": iso(start)}


def test_theme_toggle_is_on_every_page(client):
    page = client.get("/").data.decode()
    assert "data-theme-toggle" in page and 'localStorage.getItem("theme")' in page
    register(client, "Olivia", "olivia@test.dev")
    assert "data-theme-toggle" in client.get("/dashboard").data.decode()
