"""HTTP layer: thin controllers that parse requests, call a service, render a page."""

from functools import wraps

from flask import flash, g, redirect, request, url_for

from ..db import get_db
from ..services import ServiceContainer


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Please log in to continue.", "info")
            return redirect(url_for("auth.login", next=request.path))
        return view(*args, **kwargs)

    return wrapped


def services():
    """Services for this request, created on first use (so static files never touch the DB)."""
    if "services" not in g:
        g.services = ServiceContainer(get_db())
    return g.services
