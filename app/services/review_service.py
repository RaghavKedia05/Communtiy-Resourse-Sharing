from ..errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from ..models import RequestStatus
from ..repositories import BorrowRequestRepository, ReviewRepository, UserRepository
from .validation import optional_text, require_int


class ReviewService:
    """Two-way ratings after a completed loan - the core trust mechanism."""

    def __init__(self, conn, reviews: ReviewRepository, requests: BorrowRequestRepository,
                 users: UserRepository):
        self.conn = conn
        self.reviews = reviews
        self.requests = requests
        self.users = users

    def add_review(self, request_id: int, reviewer_id: int, form) -> int:
        req = self.requests.get(request_id)
        if not req:
            raise NotFoundError("Request not found.")
        if reviewer_id not in (req["owner_id"], req["borrower_id"]):
            raise PermissionDeniedError("Only people involved in this loan can review it.")
        if req["status"] != RequestStatus.RETURNED.value:
            raise ValidationError("You can leave a review once the item has been returned.")
        if self.reviews.exists(request_id, reviewer_id):
            raise ConflictError("You have already reviewed this loan.")

        rating = require_int(form.get("rating"), "Rating", 1, 5)
        comment = optional_text(form.get("comment"), "Comment", max_len=500)
        reviewee_id = req["borrower_id"] if reviewer_id == req["owner_id"] else req["owner_id"]
        with self.conn.transaction():
            return self.reviews.create(request_id, reviewer_id, reviewee_id, rating, comment)

    def summary(self, user_id: int) -> dict:
        """User details and trust stats (one query) - enough for the item page."""
        row = self.users.get_with_stats(user_id)
        if not row:
            raise NotFoundError("User not found.")
        return {"user": row, "stats": row}

    def profile(self, user_id: int) -> dict:
        return {**self.summary(user_id), "reviews": self.reviews.for_user(user_id)}
