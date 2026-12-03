"""Application factory (Factory pattern).

`create_app()` builds a fully configured Flask app. By default it is strict
(production): it refuses to start without a strong SECRET_KEY and only sends the
session cookie over HTTPS. `run.py` passes DEV_MODE=True for local use; tests call
`create_app({"DATABASE": tmp_path, "TESTING": True, ...})` for an isolated app.
"""

import logging
import os
import secrets
import time
from pathlib import Path

from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for

from . import accounts, db
from .errors import DomainError
from .formatting import FILTERS
from .models import CATEGORY_STYLE, MAX_LOAN_DAYS
from .routes import services
from .storage import MAX_UPLOAD_MB

MIN_SECRET_KEY_LENGTH = 32
SLOW_REQUEST_SECONDS = 0.5          # requests slower than this are logged as warnings
STATIC_MAX_AGE = 365 * 24 * 3600    # safe because asset URLs change when the file changes

# Endpoints that never need to know who is logged in, so they skip the user lookup
# (and, apart from photos, never open a database connection at all).
NO_USER_ENDPOINTS = {"static", "items.photo", "health"}

log = logging.getLogger(__name__)

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",      # don't let browsers guess content types
    "X-Frame-Options": "DENY",                # no embedding in other sites (clickjacking)
    "Referrer-Policy": "same-origin",         # don't leak our URLs to other sites
}


def create_app(overrides: dict | None = None) -> Flask:
    app = Flask(__name__, instance_relative_config=True)
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY", ""),
        # PostgreSQL in production (DATABASE_URL); a local SQLite file otherwise.
        DATABASE=(os.environ.get("DATABASE_URL")
                  or os.environ.get("DATABASE", str(Path(app.instance_path) / "community_share.db"))),
        MAX_CONTENT_LENGTH=MAX_UPLOAD_MB * 1024 * 1024,
        CSRF_ENABLED=True,
        DEV_MODE=False,
        SEND_FILE_MAX_AGE_DEFAULT=STATIC_MAX_AGE,
    )
    if overrides:
        app.config.update(overrides)
    _configure_security(app)

    database = db.Database.connect(app.config["DATABASE"])
    try:
        database.init_schema()          # creates tables / applies migrations if needed
    finally:
        database.close()
    app.teardown_appcontext(db.close_db)

    app.jinja_env.filters.update(FILTERS)
    # Changes whenever style.css changes, so browsers can cache it for a year
    # and still pick up a new version immediately after a deploy.
    app.config["ASSET_VERSION"] = str(int(Path(app.static_folder, "style.css").stat().st_mtime))

    @app.get("/healthz")
    def health():
        """For uptime monitors / keep-alive pings. Never touches the database."""
        return {"status": "ok"}

    _register_request_hooks(app)
    _register_error_handlers(app)
    _register_blueprints(app)
    return app


def _configure_security(app: Flask) -> None:
    relaxed = app.config["DEV_MODE"] or app.config.get("TESTING", False)
    key = app.config["SECRET_KEY"]

    if not relaxed and len(key) < MIN_SECRET_KEY_LENGTH:
        # Anyone who knows the key can forge a login cookie for any user, so a
        # missing or guessable key must stop the server, not just log a warning.
        raise RuntimeError(
            f"SECRET_KEY must be set to a random string of at least {MIN_SECRET_KEY_LENGTH} characters. "
            "Generate one with:  python -c \"import secrets; print(secrets.token_hex(32))\"")
    if not key:
        # Local development only: a fresh key per process (you get logged out on restart).
        app.config["SECRET_KEY"] = secrets.token_hex(32)
        logging.getLogger(__name__).warning("SECRET_KEY not set; using a temporary key (dev mode).")

    app.config.update(
        SESSION_COOKIE_HTTPONLY=True,          # JavaScript can't read the session cookie
        SESSION_COOKIE_SAMESITE="Lax",         # not sent on cross-site POSTs (extra CSRF defence)
        SESSION_COOKIE_SECURE=not relaxed,     # HTTPS only in production
    )

    @app.after_request
    def add_security_headers(response):
        for header, value in SECURITY_HEADERS.items():
            response.headers.setdefault(header, value)
        return response


def _register_request_hooks(app: Flask) -> None:
    @app.before_request
    def load_user_and_check_csrf():
        g.request_started = time.perf_counter()
        g.user = None
        if request.endpoint in NO_USER_ENDPOINTS:
            return
        user_id = accounts.account_for_request()      # this tab's account (see accounts.py)
        if user_id:
            # One query: the user plus both navigation badge counts.
            g.user = services().users.get_with_counts(user_id)
            if g.user is None:                         # account was deleted
                accounts.remove_account(user_id)

        if request.method == "POST" and app.config["CSRF_ENABLED"]:
            expected = session.get("csrf_token")
            sent = request.form.get("csrf_token", "")
            if not expected or not secrets.compare_digest(sent, expected):
                abort(400, description="Your session expired. Please reload the page and try again.")

    @app.url_defaults
    def keep_tab_account(endpoint, values):
        """Every link and form on a page stays on the account this tab is using."""
        user = g.get("user")
        if user is not None and endpoint not in NO_USER_ENDPOINTS:
            values.setdefault(accounts.ACCOUNT_PARAM, user["id"])

    @app.template_filter("with_account_for")
    def with_account_for_filter(url, user_id):
        return accounts.with_account(url, user_id)

    @app.template_filter("with_account")
    def with_account_filter(url):
        user = g.get("user")
        return accounts.with_account(url, user["id"] if user else None)

    @app.after_request
    def add_timing(response):
        """Server-Timing shows up in the browser's dev tools (Network -> Timing)."""
        started = g.get("request_started")
        if started is None:
            return response
        total = time.perf_counter() - started
        parts = [f"app;dur={total * 1000:.1f}"]
        database = g.get("db")
        if database is not None:
            parts.append(f'db;dur={database.query_seconds * 1000:.1f};desc="{database.query_count} queries"')
        response.headers["Server-Timing"] = ", ".join(parts)
        if total > SLOW_REQUEST_SECONDS:
            log.warning("Slow request: %s %s took %.0f ms (%s)", request.method, request.path,
                        total * 1000, parts[-1])
        return response

    @app.context_processor
    def inject_globals():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)
        user = g.get("user")
        other_ids = [i for i in accounts.signed_in_ids() if user and i != user["id"]]
        return {
            "current_user": user,
            # Only costs a query for people who actually use several accounts.
            "other_accounts": services().users.get_many(other_ids) if other_ids else [],
            "csrf_token": session["csrf_token"],
            "unread_count": user["unread_count"] if user else 0,
            "awaiting_count": user["awaiting_count"] if user else 0,
            "asset_version": app.config["ASSET_VERSION"],
            "MAX_LOAN_DAYS": MAX_LOAN_DAYS,
            "CATEGORY_STYLE": CATEGORY_STYLE,
        }


def _register_error_handlers(app: Flask) -> None:
    @app.errorhandler(DomainError)
    def handle_domain_error(err: DomainError):
        # Expected business errors: show the message and send the user back.
        if request.method == "POST":
            flash(str(err), "error")
            return redirect(request.referrer or url_for("items.browse"))
        return render_template("error.html", message=str(err), code=err.http_status), err.http_status

    @app.errorhandler(413)
    def handle_too_large(_err):
        flash(f"That photo is too large. Please choose one under {MAX_UPLOAD_MB} MB.", "error")
        return redirect(request.referrer or url_for("items.browse"))

    @app.errorhandler(400)
    @app.errorhandler(404)
    def handle_http_error(err):
        return render_template("error.html", message=err.description, code=err.code), err.code


def _register_blueprints(app: Flask) -> None:
    from .routes import auth, borrow, items, users, wants

    app.register_blueprint(auth.bp)
    app.register_blueprint(items.bp)
    app.register_blueprint(borrow.bp)
    app.register_blueprint(users.bp)
    app.register_blueprint(wants.bp)
