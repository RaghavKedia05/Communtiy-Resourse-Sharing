from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from ..errors import DomainError
from ..models import CATEGORIES
from . import login_required, services

bp = Blueprint("wants", __name__)


@bp.get("/wants")
def board():
    category = request.args.get("category", "")
    return render_template("wants/board.html", wants=services().wants.board(category),
                           categories=CATEGORIES, category=category,
                           form={"title": request.args.get("title", "")})


@bp.post("/wants")
@login_required
def post():
    try:
        want_id = services().wants.post(g.user["id"], request.form)
    except DomainError as err:
        flash(str(err), "error")
        return render_template("wants/board.html", wants=services().wants.board(), categories=CATEGORIES,
                               category="", form=request.form, open_form=True), 400
    flash("Posted! Neighbours who have one can now offer it to you.", "success")
    return redirect(url_for("wants.detail", want_id=want_id))


@bp.get("/wants/<int:want_id>")
def detail(want_id: int):
    viewer = g.user["id"] if g.user else None
    return render_template("wants/detail.html", **services().wants.detail(want_id, viewer))


@bp.post("/wants/<int:want_id>/offer")
@login_required
def offer(want_id: int):
    services().wants.offer(want_id, g.user["id"], request.form)
    flash("Thanks! They've been notified and can contact you by email.", "success")
    return redirect(url_for("wants.detail", want_id=want_id))


@bp.post("/wants/<int:want_id>/close")
@login_required
def close(want_id: int):
    services().wants.close(want_id, g.user["id"])
    flash("Marked as found. Glad it worked out!", "success")
    return redirect(url_for("wants.detail", want_id=want_id))
