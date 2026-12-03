from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for

from .. import accounts
from ..errors import DomainError
from . import services

bp = Blueprint("auth", __name__)


def _safe_next(target: str | None) -> str:
    # Only allow relative paths to avoid open-redirects.
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return url_for("items.browse")


@bp.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        f = request.form
        try:
            user_id = services().auth.register(f.get("name"), f.get("email"),
                                               f.get("password"), f.get("community"))
        except DomainError as err:
            flash(str(err), "error")
            return render_template("auth/register.html", form=f), 400
        accounts.add_account(user_id)
        flash("Welcome! Start by listing something you own, or browse what neighbours share.", "success")
        return redirect(accounts.with_account(url_for("items.browse"), user_id))
    return render_template("auth/register.html", form={})


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        try:
            user = services().auth.authenticate(request.form.get("email"), request.form.get("password"))
        except DomainError as err:
            flash(str(err), "error")
            return render_template("auth/login.html", form=request.form), 401
        # Adds to any accounts already signed in on this browser; this tab switches to it.
        accounts.add_account(user["id"])
        return redirect(accounts.with_account(_safe_next(request.args.get("next")), user["id"]))
    return render_template("auth/login.html", form={})


@bp.post("/logout")
def logout():
    """Log out of this tab's account (or all of them), leaving other accounts signed in."""
    if request.args.get("all") or g.user is None:
        session.clear()
    else:
        accounts.remove_account(g.user["id"])
        flash(f"Logged out of {g.user['name']}.", "info")
    g.user = None                     # links built from here on carry no account
    return redirect(url_for("items.browse"))
