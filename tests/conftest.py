import os
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import create_app, db  # noqa: E402
from app.services import ServiceContainer  # noqa: E402

TODAY = date(2026, 3, 10)


class FixedClock:
    """Controllable 'today' so date rules are deterministic in tests."""

    def __init__(self, today: date):
        self.today = today

    def __call__(self) -> date:
        return self.today


@pytest.fixture
def database_url(tmp_path):
    """A fresh, empty database for every test.

    SQLite by default (no setup needed). Set TEST_DATABASE_URL to run the whole
    suite against PostgreSQL instead, e.g.
        TEST_DATABASE_URL=postgresql://postgres@localhost:5432/sharecircle_test
    """
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        return str(tmp_path / "test.db")
    database = db.Database.connect(url)
    database.drop_all()
    database.close()
    return url


@pytest.fixture
def clock():
    return FixedClock(TODAY)


@pytest.fixture
def conn(database_url):
    connection = db.Database.connect(database_url)
    connection.init_schema()
    yield connection
    connection.close()


@pytest.fixture
def svc(conn, clock):
    return ServiceContainer(conn, clock=clock)


@pytest.fixture
def users(svc):
    """Three registered users: owner, borrower and an unrelated third party."""
    return {
        "owner": svc.auth.register("Olivia Owner", "owner@test.dev", "password123", "Hostel A"),
        "borrower": svc.auth.register("Ben Borrower", "ben@test.dev", "password123", "Hostel A"),
        "other": svc.auth.register("Sam Stranger", "sam@test.dev", "password123", "Hostel B"),
    }


@pytest.fixture
def item_id(svc, users):
    return svc.items.create(users["owner"], {
        "title": "Scientific calculator", "description": "fx-991", "category": "Calculators & Stationery",
        "condition": "Good", "max_days": "5"})


def iso(d: date) -> str:
    return d.isoformat()


@pytest.fixture
def app(database_url):
    return create_app({"DATABASE": database_url, "TESTING": True,
                       "CSRF_ENABLED": False, "SECRET_KEY": "test"})


@pytest.fixture
def client(app):
    return app.test_client()


def hand_over(svc, request_id: int, owner_id: int):
    """Mark handed over the way the app requires: with the borrower's 4-digit code."""
    code = svc.borrow.requests.get(request_id)["handover_code"]
    return svc.borrow.perform(request_id, owner_id, "handover", {"code": code})
