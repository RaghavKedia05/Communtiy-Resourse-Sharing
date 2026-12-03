from flask import Blueprint, g, render_template

from . import login_required, services

bp = Blueprint("users", __name__)


@bp.get("/users/<int:user_id>")
def profile(user_id: int):
    return render_template("users/profile.html", **services().reviews.profile(user_id))


@bp.get("/notifications")
@login_required
def notifications():
    items = services().notifications.for_user(g.user["id"])
    services().mark_notifications_read(g.user["id"])
    g.user = {**g.user, "unread_count": 0}          # the badge disappears on this very page
    return render_template("users/notifications.html", notifications=items)
