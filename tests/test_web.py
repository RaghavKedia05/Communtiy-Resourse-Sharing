"""Integration tests: real HTTP requests through Flask, templates and SQLite."""

import re
from datetime import date, timedelta

from app import create_app


def register(client, name, email, community="Hostel A"):
    return client.post("/register", data={"name": name, "email": email, "password": "password123",
                                          "community": community}, follow_redirects=True)


def login(client, email):
    return client.post("/login", data={"email": email, "password": "password123"}, follow_redirects=True)


def logout(client):
    client.post("/logout")


def create_item(client, title="Cordless drill"):
    resp = client.post("/items/new", data={"title": title, "description": "18V", "category": "Tools & DIY",
                                           "condition": "Good", "max_days": "3"})
    assert resp.status_code == 302
    return int(re.search(r"/items/(\d+)", resp.headers["Location"]).group(1))


def test_browse_is_public(client):
    resp = client.get("/")
    assert resp.status_code == 200 and b"Borrow it from a neighbour" in resp.data


def test_protected_pages_redirect_to_login(client):
    for path in ("/items/new", "/requests", "/my/items", "/notifications"):
        resp = client.get(path)
        assert resp.status_code == 302 and "/login" in resp.headers["Location"]


def test_register_shows_validation_errors(client):
    resp = client.post("/register", data={"name": "X", "email": "bad", "password": "password123",
                                          "community": "A"})
    assert resp.status_code == 400 and b"valid email" in resp.data


def test_end_to_end_borrow_flow(client):
    register(client, "Olivia", "olivia@test.dev")
    item_id = create_item(client)
    logout(client)

    register(client, "Ben", "ben@test.dev")
    start = date.today() + timedelta(days=1)
    resp = client.post(f"/items/{item_id}/request", data={
        "start_date": start.isoformat(), "end_date": (start + timedelta(days=1)).isoformat(),
        "message": "shelves"}, follow_redirects=True)
    assert b"Request sent" in resp.data and b"Pending" in resp.data
    logout(client)

    login(client, "olivia@test.dev")
    assert b'class="pill">1<' in client.get("/").data              # unread notification badge
    page = client.get("/requests").data.decode()
    request_id = re.search(r"/requests/(\d+)/approve", page).group(1)

    resp = client.post(f"/requests/{request_id}/approve", follow_redirects=True)
    assert "Approved" in resp.data.decode()

    # The borrower sees a 4-digit code; the owner can't mark it handed over without it.
    logout(client)
    login(client, "ben@test.dev")
    code = re.search(r'class="code"[^>]*>(\d{4})<', client.get("/requests?tab=outgoing").data.decode()).group(1)
    logout(client)
    login(client, "olivia@test.dev")
    wrong = client.post(f"/requests/{request_id}/handover", data={"code": "0000" if code != "0000" else "1111"},
                        follow_redirects=True)
    assert "doesn" in wrong.data.decode() and "match" in wrong.data.decode()

    for action, expected, data in (("handover", "Borrowed", {"code": code}), ("return", "Returned", {})):
        resp = client.post(f"/requests/{request_id}/{action}", data=data, follow_redirects=True)
        assert resp.status_code == 200 and expected in resp.data.decode()

    resp = client.post(f"/requests/{request_id}/review", data={"rating": "5", "comment": "Great"},
                       follow_redirects=True)
    assert b"Thanks! Your review" in resp.data
    profile = client.get("/users/2").data.decode()
    assert "Great" in profile


def test_domain_errors_are_flashed_not_500(client):
    register(client, "Olivia", "olivia@test.dev")
    item_id = create_item(client)
    past = (date.today() - timedelta(days=3)).isoformat()
    # Owner trying to borrow own item -> friendly message.
    resp = client.post(f"/items/{item_id}/request", data={"start_date": past, "end_date": past},
                       headers={"Referer": f"/items/{item_id}"}, follow_redirects=True)
    assert resp.status_code == 200 and b"cannot borrow your own item" in resp.data


def test_missing_item_is_404(client):
    assert client.get("/items/999").status_code == 404


def test_csrf_protection_blocks_forged_posts(tmp_path):
    app = create_app({"DATABASE": str(tmp_path / "csrf.db"), "TESTING": True, "SECRET_KEY": "t"})
    client = app.test_client()
    resp = client.post("/register", data={"name": "X", "email": "x@test.dev",
                                          "password": "password123", "community": "A"})
    assert resp.status_code == 400 and b"session expired" in resp.data
