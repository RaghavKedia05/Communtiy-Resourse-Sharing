"""Application factory (Factory pattern).

`create_app()` builds a fully configured Flask app. Production uses the default
config; tests call `create_app({"DATABASE": tmp_path, ...})` to get an isolated
app with its own database.
"""

import os
import secrets
from pathlib import Path

from flask import Flask, abort, flash, g, redirect, render_template, request, session

from . import db
from .errors import DomainError
from .services import ServiceContainer


def create_app(overrides: dict | None = None) -> Flask:
    app = Flask(__name__, instance_relative_config=True)
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-only-change-me"),
        DATABASE=os.environ.get("DATABASE", str(Path(app.instance_path) / "community_share.db")),
        CSRF_ENABLED=True,
    )
    if overrides:
        app.config.update(overrides)

    with app.app_context():
        conn = db.connect(app.config["DATABASE"])
        db.init_schema(conn)
        conn.close()
    app.teardown_appcontext(db.close_db)

    _register_request_hooks(app)
    _register_error_handlers(app)
    _register_blueprints(app)
    return app


def _register_request_hooks(app: Flask) -> None:
    @app.before_request
    def load_user_and_check_csrf():
        g.services = ServiceContainer(db.get_db())
        user_id = session.get("user_id")
        g.user = g.services.users.get(user_id) if user_id else None
        if g.user is None:
            session.pop("user_id", None)

        if request.method == "POST" and app.config["CSRF_ENABLED"]:
            expected = session.get("csrf_token")
            sent = request.form.get("csrf_token", "")
            if not expected or not secrets.compare_digest(sent, expected):
                abort(400, description="Your session expired. Please reload the page and try again.")

    @app.context_processor
    def inject_globals():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)
        unread = g.services.notifications.unread_count(g.user["id"]) if g.get("user") else 0
        return {"current_user": g.get("user"), "csrf_token": session["csrf_token"],
                "unread_count": unread}


def _register_error_handlers(app: Flask) -> None:
    @app.errorhandler(DomainError)
    def handle_domain_error(err: DomainError):
        # Expected business errors: show the message and send the user back.
        if request.method == "POST":
            flash(str(err), "error")
            return redirect(request.referrer or "/")
        return render_template("error.html", message=str(err), code=err.http_status), err.http_status

    @app.errorhandler(400)
    @app.errorhandler(404)
    def handle_http_error(err):
        return render_template("error.html", message=err.description, code=err.code), err.code


def _register_blueprints(app: Flask) -> None:
    from .routes import auth, borrow, items, users

    app.register_blueprint(auth.bp)
    app.register_blueprint(items.bp)
    app.register_blueprint(borrow.bp)
    app.register_blueprint(users.bp)
