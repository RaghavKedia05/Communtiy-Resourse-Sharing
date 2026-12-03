from ..errors import ConflictError, NotFoundError, PermissionDeniedError
from ..models import BLOCKING_STATUSES, CATEGORIES, CONDITIONS, MAX_LOAN_DAYS
from ..repositories import BorrowRequestRepository, ItemRepository
from .validation import optional_text, require_choice, require_int, require_text


class ItemService:
    def __init__(self, conn, items: ItemRepository, requests: BorrowRequestRepository, clock):
        self.conn = conn
        self.items = items
        self.requests = requests
        self.clock = clock

    # ---- queries -------------------------------------------------------
    def get(self, item_id: int) -> dict:
        item = self.items.get(item_id)
        if not item:
            raise NotFoundError("Item not found.")
        return item

    def search(self, query="", category="", community="", available_only=False) -> list[dict]:
        return self.items.search(
            query=(query or "").strip()[:100],
            category=category if category in CATEGORIES else "",
            community=(community or "").strip(),
            available_only=bool(available_only),
        )

    def upcoming_bookings(self, item_id: int) -> list[dict]:
        return self.requests.upcoming_bookings(item_id, self.clock().isoformat())

    def owned_by(self, owner_id: int) -> list[dict]:
        return self.items.by_owner(owner_id)

    def communities(self) -> list[str]:
        return self.items.communities()

    # ---- commands ------------------------------------------------------
    def create(self, owner_id: int, form) -> int:
        data = self._validate(form)
        with self.conn:
            return self.items.create(owner_id, data)

    def update(self, item_id: int, owner_id: int, form) -> None:
        self._get_owned(item_id, owner_id)
        data = self._validate(form)
        with self.conn:
            self.items.update(item_id, data)

    def set_active(self, item_id: int, owner_id: int, active: bool) -> None:
        self._get_owned(item_id, owner_id)
        if not active:
            today = self.clock().isoformat()
            # Don't let an owner unlist an item someone is relying on.
            if self.requests.find_overlapping(item_id, today, "9999-12-31", BLOCKING_STATUSES, today):
                raise ConflictError("This item has an approved or active loan. "
                                    "Complete or cancel it before unlisting.")
        with self.conn:
            self.items.set_active(item_id, active)

    # ---- helpers -------------------------------------------------------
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
        }
