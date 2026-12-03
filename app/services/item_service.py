from ..availability import next_free
from ..errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from ..models import BLOCKING_STATUSES, CATEGORIES, CONDITIONS, MAX_LOAN_DAYS
from ..repositories import BorrowRequestRepository, ItemRepository, PhotoRepository
from ..storage import has_upload, process_image
from .validation import optional_text, require_choice, require_int, require_text


class ItemService:
    def __init__(self, conn, items: ItemRepository, requests: BorrowRequestRepository,
                 photos: PhotoRepository, clock):
        self.conn = conn
        self.items = items
        self.requests = requests
        self.photos = photos
        self.clock = clock

    # ---- queries -------------------------------------------------------
    def get(self, item_id: int) -> dict:
        item = self.items.get(item_id)
        if not item:
            raise NotFoundError("Item not found.")
        return item

    def search(self, query="", category="", community="", available_only=False) -> list[dict]:
        items = self.items.search(
            query=(query or "").strip()[:100],
            category=category if category in CATEGORIES else "",
            community=(community or "").strip(),
            available_only=bool(available_only),
        )
        # One extra query for all cards, not one per card.
        bookings = self.requests.bookings_for_items([i["id"] for i in items], self.clock().isoformat())
        for item in items:
            item.update(next_free(bookings.get(item["id"], []), self.clock()))
        return items

    def availability(self, bookings: list[dict]) -> dict:
        return next_free(bookings, self.clock())

    def upcoming_bookings(self, item_id: int) -> list[dict]:
        return self.requests.upcoming_bookings(item_id, self.clock().isoformat())

    def owned_by(self, owner_id: int) -> list[dict]:
        return self.items.by_owner(owner_id)

    def communities(self) -> list[str]:
        return self.items.communities()

    # ---- commands ------------------------------------------------------
    def create(self, owner_id: int, form, photo=None) -> int:
        data = self._validate(form)
        image = self._process_photo(photo)       # validate before touching the database
        with self.conn.transaction():
            photo_id = self.photos.create(image) if image else None
            return self.items.create(owner_id, data, photo_id)

    def update(self, item_id: int, owner_id: int, form, photo=None, remove_photo=False) -> None:
        item = self._get_owned(item_id, owner_id)
        data = self._validate(form)
        image = self._process_photo(photo)
        with self.conn.transaction():
            self.items.update(item_id, data)
            if image or remove_photo:
                new_photo_id = self.photos.create(image) if image else None
                self.items.set_photo(item_id, new_photo_id)
                self.photos.delete(item["photo_id"])

    def photo(self, photo_id: str) -> bytes:
        data = self.photos.get(photo_id)
        if data is None:
            raise NotFoundError("Photo not found.")
        return data

    def set_active(self, item_id: int, owner_id: int, active: bool) -> None:
        self._get_owned(item_id, owner_id)
        if not active:
            today = self.clock().isoformat()
            # Don't let an owner unlist an item someone is relying on.
            if self.requests.find_overlapping(item_id, today, "9999-12-31", BLOCKING_STATUSES, today):
                raise ConflictError("This item has an approved or active loan. "
                                    "Complete or cancel it before unlisting.")
        with self.conn.transaction():
            self.items.set_active(item_id, active)

    # ---- helpers -------------------------------------------------------
    @staticmethod
    def _process_photo(photo) -> bytes | None:
        return process_image(photo) if has_upload(photo) else None

    def _get_owned(self, item_id: int, owner_id: int) -> dict:
        item = self.get(item_id)
        if item["owner_id"] != owner_id:
            raise PermissionDeniedError("You can only manage your own items.")
        return item

    @staticmethod
    def _validate(form) -> dict:
        return {
            "title": require_text(form.get("title"), "Title", max_len=100),
            "description": optional_text(form.get("description"), "Description", max_len=1000),
            "category": require_choice(form.get("category"), "Category", CATEGORIES),
            "condition": require_choice(form.get("condition"), "Condition", CONDITIONS),
            "max_days": require_int(form.get("max_days"), "Maximum loan days", 1, MAX_LOAN_DAYS),
            "estimated_price": _optional_price(form.get("estimated_price")),
        }


def _optional_price(value) -> int | None:
    """What it would cost to buy, in whole rupees. Optional: powers the impact counter."""
    text = (value or "").strip().replace(",", "").lstrip("₹").strip()
    if not text:
        return None
    try:
        price = int(float(text))
    except ValueError:
        raise ValidationError("Estimated price must be a number, like 1500.") from None
    if not 0 <= price <= 10_000_000:
        raise ValidationError("Estimated price must be between 0 and 1,00,00,000.")
    return price
