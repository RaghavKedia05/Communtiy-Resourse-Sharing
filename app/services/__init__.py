"""Composition root: builds every service for one database connection (PostgreSQL or SQLite).

Routes ask for `services.borrow`, `services.items`, ... instead of constructing
repositories themselves. Tests build the same container with a temp database
and a fixed clock - no Flask needed.
"""

from datetime import date

from ..events import EventBus
from ..listeners import NotificationListener
from ..repositories import (BorrowRequestRepository, ItemRepository, NotificationRepository,
                            PhotoRepository, ReviewRepository, UserRepository, WantRepository)
from .auth_service import AuthService
from .borrow_service import BorrowService
from .item_service import ItemService
from .review_service import ReviewService
from .want_service import WantService


class ServiceContainer:
    def __init__(self, conn, clock=date.today):
        users = UserRepository(conn)
        items = ItemRepository(conn)
        requests = BorrowRequestRepository(conn)
        reviews = ReviewRepository(conn)
        self.notifications = NotificationRepository(conn)

        bus = EventBus()
        bus.subscribe(NotificationListener(self.notifications))

        self.auth = AuthService(conn, users)
        self.items = ItemService(conn, items, requests, PhotoRepository(conn), clock)
        self.borrow = BorrowService(conn, items, requests, reviews, bus, clock, users)
        self.wants = WantService(conn, WantRepository(conn), items, self.notifications, clock)
        self.reviews = ReviewService(conn, reviews, requests, users)
        self.users = users
        self._conn = conn

    def mark_notifications_read(self, user_id: int) -> None:
        with self._conn.transaction():
            self.notifications.mark_all_read(user_id)
