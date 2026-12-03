"""Production hardening: secret key, cookies, headers and the seed guard."""

import pytest

import seed
from app import create_app

STRONG_KEY = "x" * 64


@pytest.fixture(autouse=True)
def no_env_secret(monkeypatch):
    monkeypatch.delenv("SECRET_KEY", raising=False)


@pytest.mark.parametrize("key", ["", "short-and-guessable"])
def test_production_refuses_missing_or_weak_secret_key(tmp_path, key):
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        create_app({"DATABASE": str(tmp_path / "p.db"), "SECRET_KEY": key})


def test_production_reads_secret_key_from_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("SECRET_KEY", STRONG_KEY)
    app = create_app({"DATABASE": str(tmp_path / "p.db")})
    assert app.config["SECRET_KEY"] == STRONG_KEY
    assert app.config["SESSION_COOKIE_SECURE"] is True
    assert app.config["SESSION_COOKIE_HTTPONLY"] is True
    assert app.config["SESSION_COOKIE_SAMESITE"] == "Lax"


def test_dev_mode_runs_without_key_over_http(tmp_path):
    app = create_app({"DATABASE": str(tmp_path / "d.db"), "DEV_MODE": True})
    assert len(app.config["SECRET_KEY"]) >= 32          # temporary random key
    assert app.config["SESSION_COOKIE_SECURE"] is False


def test_security_headers_on_every_response(client):
    resp = client.get("/")
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["X-Frame-Options"] == "DENY"
    assert resp.headers["Referrer-Policy"] == "same-origin"


def test_seed_refuses_to_wipe_existing_accounts(tmp_path, monkeypatch, capsys):
    db_file = tmp_path / "live.db"
    monkeypatch.setenv("DATABASE", str(db_file))
    assert seed.main([]) == 0                            # empty DB: seeding allowed

    assert seed.main([]) == 1                            # now has accounts: refused
    assert "Refusing to seed" in capsys.readouterr().err

    assert seed.main(["--reset"]) == 0                   # explicit reset still works


def test_seed_needs_private_password_for_live_database(monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:secret@db.example.com/live")
    monkeypatch.delenv("SEED_PASSWORD", raising=False)
    assert seed.main([]) == 1                            # refused before any connection attempt
    assert "SEED_PASSWORD" in capsys.readouterr().err
    monkeypatch.setenv("SEED_PASSWORD", "short")
    assert seed.main([]) == 1                            # too short is refused too
