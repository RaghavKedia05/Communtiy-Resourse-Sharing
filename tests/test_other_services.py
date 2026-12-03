from datetime import timedelta

import pytest

from app.errors import ConflictError, PermissionDeniedError, ValidationError
from conftest import TODAY, iso


def _loan(svc, users, item_id, clock, finish=True):
    form = {"start_date": iso(TODAY + timedelta(days=1)), "end_date": iso(TODAY + timedelta(days=2))}
    rid = svc.borrow.request_item(users["borrower"], item_id, form)
    svc.borrow.perform(rid, users["owner"], "approve")
    svc.borrow.perform(rid, users["owner"], "handover")
    if finish:
        svc.borrow.perform(rid, users["owner"], "return")
    return rid


# ---- auth ------------------------------------------------------------------

def test_register_and_login(svc):
    uid = svc.auth.register("Asha", "Asha@Example.com ", "password123", "Hostel C")
    assert svc.auth.authenticate("asha@example.com", "password123")["id"] == uid


def test_password_is_hashed(svc):
    uid = svc.auth.register("Asha", "asha@example.com", "password123", "Hostel C")
    assert svc.users.get(uid)["password_hash"] != "password123"


@pytest.mark.parametrize("name, email, password, community", [
    ("", "a@b.co", "password123", "X"),
    ("A", "not-an-email", "password123", "X"),
    ("A", "a@b.co", "short", "X"),
    ("A", "a@b.co", "password123", "  "),
])
def test_register_validation(svc, name, email, password, community):
    with pytest.raises(ValidationError):
        svc.auth.register(name, email, password, community)


def test_duplicate_email_rejected(svc, users):
    with pytest.raises(ConflictError):
        svc.auth.register("Dup", "OWNER@test.dev", "password123", "Hostel A")


def test_wrong_password_rejected(svc, users):
    with pytest.raises(ValidationError, match="Invalid email or password"):
        svc.auth.authenticate("owner@test.dev", "wrong-password")
    with pytest.raises(ValidationError, match="Invalid email or password"):
        svc.auth.authenticate("nobody@test.dev", "password123")


# ---- items -----------------------------------------------------------------

@pytest.mark.parametrize("override, message", [
    ({"title": "   "}, "Title"),
    ({"category": "Weapons"}, "category"),
    ({"condition": "Broken"}, "condition"),
    ({"max_days": "0"}, "between 1 and 30"),
    ({"max_days": "abc"}, "whole number"),
])
def test_item_validation(svc, users, override, message):
    form = {"title": "Drill", "category": "Tools & DIY", "condition": "Good", "max_days": "3", **override}
    with pytest.raises(ValidationError, match=message):
        svc.items.create(users["owner"], form)


def test_only_owner_can_edit_or_unlist(svc, users, item_id):
    form = {"title": "Hacked", "category": "Other", "condition": "Good", "max_days": "1"}
    with pytest.raises(PermissionDeniedError):
        svc.items.update(item_id, users["other"], form)
    with pytest.raises(PermissionDeniedError):
        svc.items.set_active(item_id, users["other"], False)


def test_search_filters(svc, users, item_id):
    svc.items.create(users["other"], {"title": "Cricket bat", "category": "Sports & Outdoors",
                                      "condition": "Fair", "max_days": "2"})
    assert [i["title"] for i in svc.items.search(query="calc")] == ["Scientific calculator"]
    assert len(svc.items.search(category="Sports & Outdoors")) == 1
    assert len(svc.items.search(community="Hostel B")) == 1
    assert len(svc.items.search(category="Not a category")) == 2   # invalid filter ignored


def test_available_only_hides_lent_items(svc, users, item_id, clock):
    _loan(svc, users, item_id, clock, finish=False)
    assert svc.items.search(available_only=True) == []
    assert len(svc.items.search()) == 1


def test_unlisted_items_hidden_from_search(svc, users, item_id):
    svc.items.set_active(item_id, users["owner"], False)
    assert svc.items.search() == []
    assert len(svc.items.owned_by(users["owner"])) == 1


def test_cannot_unlist_item_with_active_loan(svc, users, item_id, clock):
    _loan(svc, users, item_id, clock, finish=False)
    with pytest.raises(ConflictError):
        svc.items.set_active(item_id, users["owner"], False)


# ---- reviews -----------------------------------------------------------------

def test_both_parties_can_review_once(svc, users, item_id, clock):
    rid = _loan(svc, users, item_id, clock)
    svc.reviews.add_review(rid, users["owner"], {"rating": "5", "comment": "On time"})
    svc.reviews.add_review(rid, users["borrower"], {"rating": "4"})
    with pytest.raises(ConflictError):
        svc.reviews.add_review(rid, users["owner"], {"rating": "1"})

    borrower = svc.reviews.profile(users["borrower"])
    assert borrower["stats"]["avg_rating"] == 5 and borrower["stats"]["times_borrowed"] == 1
    assert svc.reviews.profile(users["owner"])["stats"]["times_lent"] == 1


def test_review_rules(svc, users, item_id, clock):
    rid = _loan(svc, users, item_id, clock, finish=False)
    with pytest.raises(ValidationError, match="returned"):
        svc.reviews.add_review(rid, users["owner"], {"rating": "5"})
    svc.borrow.perform(rid, users["owner"], "return")
    with pytest.raises(PermissionDeniedError):
        svc.reviews.add_review(rid, users["other"], {"rating": "5"})
    with pytest.raises(ValidationError, match="between 1 and 5"):
        svc.reviews.add_review(rid, users["owner"], {"rating": "9"})
