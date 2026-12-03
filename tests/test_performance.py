"""Guards for the speed work: pages must stay cheap in database round trips.

On a hosted database every query is a network round trip (often 5-50 ms), so a
change that quietly adds queries to every page makes the whole site slower. These
tests read the query count from the Server-Timing header the app sends.
"""

import re
from datetime import date, timedelta

from app import db

from test_web import create_item, login, logout, register

# Upper bounds, not exact counts: lower is always fine.
MAX_QUERIES = {
    "/": 5,                 # user + badges, items, their bookings (free from), communities, impact
    "/requests": 4,         # user + badges, incoming, outgoing, reviewed ids
    "/my/items": 2,
    "/notifications": 3,    # user + badges, list, mark read
    "/users/1": 3,          # user + badges, profile with stats, reviews
}


def queries(resp) -> int:
    match = re.search(r'desc="(\d+) queries"', resp.headers.get("Server-Timing", ""))
    return int(match.group(1)) if match else 0


def test_pages_stay_within_query_budget(client):
    register(client, "Olivia", "olivia@test.dev")
    item_id = create_item(client)
    for path, budget in {**MAX_QUERIES, f"/items/{item_id}": 4}.items():
        resp = client.get(path)
        assert resp.status_code == 200, path
        assert queries(resp) <= budget, f"{path} ran {queries(resp)} queries (budget {budget})"


def test_static_files_and_health_check_never_open_a_connection(client, monkeypatch):
    register(client, "Olivia", "olivia@test.dev")       # logged in: still no user lookup

    def fail(*_args, **_kwargs):
        raise AssertionError("opened a database connection")

    monkeypatch.setattr(db.Database, "connect", classmethod(fail))
    assert client.get("/healthz").get_json() == {"status": "ok"}
    css = client.get("/static/style.css")
    assert css.status_code == 200
    assert "max-age=31536000" in css.headers["Cache-Control"]


def test_stylesheet_url_is_versioned(client, app):
    page = client.get("/").data.decode()
    assert f"style.css?v={app.config['ASSET_VERSION']}" in page


def test_badge_counts_come_from_the_single_user_query(client):
    register(client, "Olivia", "olivia@test.dev")
    item_id = create_item(client)
    logout(client)
    register(client, "Ben", "ben@test.dev")
    start = date.today() + timedelta(days=1)
    client.post(f"/items/{item_id}/request", data={
        "start_date": start.isoformat(), "end_date": (start + timedelta(days=1)).isoformat()})
    logout(client)

    login(client, "olivia@test.dev")
    page = client.get("/").data.decode()
    assert 'class="pill">1<' in page                     # one unread notification
    assert 'class="count"' in page and ">1</span>" in page   # one request awaiting an answer
    # Opening notifications clears the bell badge on that same page.
    assert 'class="pill"' not in client.get("/notifications").data.decode()
    assert 'class="pill"' not in client.get("/").data.decode()


def test_server_timing_header_is_sent(client):
    resp = client.get("/")
    assert resp.headers["Server-Timing"].startswith("app;dur=")
