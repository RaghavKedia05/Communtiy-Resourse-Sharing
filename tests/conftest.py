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
def clock():
    return FixedClock(TODAY)


@pytest.fixture
def conn(tmp_path):
    connection = db.connect(str(tmp_path / "test.db"))
    db.init_schema(connection)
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
def app(tmp_path):
    return create_app({"DATABASE": str(tmp_path / "web.db"), "TESTING": True,
                       "CSRF_ENABLED": False, "SECRET_KEY": "test"})


@pytest.fixture
def client(app):
    return app.test_client()
