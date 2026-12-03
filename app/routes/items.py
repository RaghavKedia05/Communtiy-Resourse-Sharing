from datetime import date, timedelta

from flask import Blueprint, flash, g, make_response, redirect, render_template, request, url_for

from ..errors import DomainError
from ..models import CATEGORIES, CONDITIONS
from . import login_required, services

bp = Blueprint("items", __name__)


@bp.get("/")
def browse():
    args = request.args
    items = services().items.search(
        query=args.get("q", ""), category=args.get("category", ""),
        community=args.get("community", ""), available_only=args.get("available") == "1")
    return render_template("items/browse.html", items=items, categories=CATEGORIES,
                           communities=services().items.communities(), filters=args,
                           community_saved=services().users.community_savings())


@bp.get("/items/<int:item_id>")
def detail(item_id: int):
    item = services().items.get(item_id)
    if not item["is_active"] and (g.user is None or g.user["id"] != item["owner_id"]):
        return render_template("error.html", message="This item is no longer listed.", code=404), 404
    owner = services().reviews.summary(item["owner_id"])
    bookings = services().items.upcoming_bookings(item_id)
    availability = services().items.availability(bookings)
    today = date.today()
    # Start the date picker on the first free day, so people don't have to guess.
    start = date.fromisoformat(availability["free_from"]) if availability["free_from"] else today
    return render_template(
        "items/detail.html", item=item, owner=owner, bookings=bookings, availability=availability,
        min_start=today.isoformat(), default_start=start.isoformat(),
        default_end=(start + timedelta(days=min(2, item["max_days"]) - 1)).isoformat())


@bp.route("/items/new", methods=["GET", "POST"])
@login_required
def create():
    if request.method == "POST":
        try:
            item_id = services().items.create(g.user["id"], request.form, request.files.get("photo"))
        except DomainError as err:
            flash(str(err), "error")
            return _form("New listing", request.form), 400
        flash("Your item is now listed. Thanks for sharing!", "success")
        return redirect(url_for("items.detail", item_id=item_id))
    return _form("New listing", {"max_days": 7})


@bp.route("/items/<int:item_id>/edit", methods=["GET", "POST"])
@login_required
def edit(item_id: int):
    item = services().items.get(item_id)
    if item["owner_id"] != g.user["id"]:
        return render_template("error.html", message="You can only edit your own items.", code=403), 403
    if request.method == "POST":
        try:
            services().items.update(item_id, g.user["id"], request.form, request.files.get("photo"),
                                   remove_photo=request.form.get("remove_photo") == "1")
        except DomainError as err:
            flash(str(err), "error")
            return _form("Edit listing", {**request.form, "photo_id": item["photo_id"]}), 400
        flash("Listing updated.", "success")
        return redirect(url_for("items.detail", item_id=item_id))
    return _form("Edit listing", item)


@bp.post("/items/<int:item_id>/active")
@login_required
def toggle_active(item_id: int):
    active = request.form.get("active") == "1"
    services().items.set_active(item_id, g.user["id"], active)
    flash("Item relisted." if active else "Item unlisted. It no longer appears in search.", "success")
    return redirect(url_for("items.mine"))


@bp.get("/my/items")
@login_required
def mine():
    return render_template("items/mine.html", items=services().items.owned_by(g.user["id"]))


@bp.get("/photos/<photo_id>.jpg")
def photo(photo_id: str):
    data = services().items.photo(photo_id)
    response = make_response(data)
    response.headers["Content-Type"] = "image/jpeg"
    # Photo ids are random and never reused, so browsers may cache them for a long time.
    response.headers["Cache-Control"] = "public, max-age=2592000, immutable"
    return response


def _form(heading: str, form):
    return render_template("items/form.html", heading=heading, form=form,
                           categories=CATEGORIES, conditions=CONDITIONS)
