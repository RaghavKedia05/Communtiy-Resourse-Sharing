from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from . import login_required, services

bp = Blueprint("borrow", __name__)

ACTION_MESSAGES = {
    "approve": "Request approved. The borrower has been notified.",
    "reject": "Request declined.",
    "cancel": "Booking cancelled.",
    "handover": "Marked as handed over. Enjoy the good karma!",
    "return": "Return confirmed. Don't forget to rate the borrower.",
    "report_return": "Thanks! The owner has been asked to confirm they got it back.",
    "request_extension": "Asked for more time. You'll be notified when the owner answers.",
    "approve_extension": "Extension approved. The new return date is saved.",
    "decline_extension": "Extension declined. The original return date stays.",
}


@bp.post("/items/<int:item_id>/request")
@login_required
def request_item(item_id: int):
    services().borrow.request_item(g.user["id"], item_id, request.form)
    flash("Request sent! You'll be notified when the owner responds.", "success")
    return redirect(url_for("borrow.dashboard", tab="outgoing"))


@bp.get("/requests")
@login_required
def dashboard():
    data = services().borrow.dashboard(g.user["id"])
    tab = request.args.get("tab", "incoming")
    return render_template("requests/dashboard.html", tab=tab, **data)


@bp.get("/loans")          # old address, kept so existing links still work
@bp.get("/dashboard")
@login_required
def loans():
    """What I've lent and borrowed right now, and a calendar of when things are due."""
    data = services().borrow.overview(g.user["id"], request.args.get("month"))
    return render_template("requests/loans.html", **data)


@bp.post("/requests/<int:request_id>/<action>")
@login_required
def act(request_id: int, action: str):
    services().borrow.perform(request_id, g.user["id"], action, request.form)
    flash(ACTION_MESSAGES.get(action, "Done."), "success")
    return redirect(request.referrer or url_for("borrow.dashboard"))


@bp.post("/requests/<int:request_id>/review")
@login_required
def review(request_id: int):
    services().reviews.add_review(request_id, g.user["id"], request.form)
    flash("Thanks! Your review helps the community trust each other.", "success")
    return redirect(request.referrer or url_for("borrow.dashboard"))
