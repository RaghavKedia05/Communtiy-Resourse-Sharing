"""Data-access layer (Repository pattern).

All SQL lives here, written once in the subset that PostgreSQL and SQLite share
(`?` placeholders are translated by `Database`). Services work with plain dicts
and never build queries. Repositories never commit - the service decides the
transaction boundary with `with db.transaction():`.
"""

import uuid
from datetime import datetime, timezone
from typing import Optional

from .db import Database
from .models import BLOCKING_STATUSES

# Rounded average rating as a float on both databases (PostgreSQL would return Decimal).
_AVG_RATING = "CAST(ROUND(AVG(rating), 1) AS DOUBLE PRECISION)"


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _placeholders(values) -> str:
    return ",".join("?" * len(values))


class UserRepository:
    def __init__(self, db: Database):
        self.db = db

    def create(self, name: str, email: str, password_hash: str, community: str) -> int:
        return self.db.scalar(
            "INSERT INTO users (name, email, password_hash, community) VALUES (?, ?, ?, ?) RETURNING id",
            (name, email, password_hash, community))

    def get(self, user_id: int) -> Optional[dict]:
        return self.db.one("SELECT * FROM users WHERE id = ?", (user_id,))

    def get_by_email(self, email: str) -> Optional[dict]:
        return self.db.one("SELECT * FROM users WHERE email = ?", (email,))

    def get_with_counts(self, user_id: int) -> Optional[dict]:
        """The logged-in user plus the two navigation badge counts, in ONE round trip.

        Loaded on every page, so it matters that this is a single query.
        """
        return self.db.one(
            """
            SELECT u.*,
              (SELECT COUNT(*) FROM notifications n
                 WHERE n.user_id = u.id AND n.is_read = 0)                     AS unread_count,
              (SELECT COUNT(*) FROM borrow_requests r JOIN items i ON i.id = r.item_id
                 WHERE i.owner_id = u.id AND (
                       r.status = 'PENDING'
                    OR (r.status IN ('APPROVED', 'BORROWED') AND r.extension_until IS NOT NULL)
                    OR (r.status = 'BORROWED' AND r.return_reported_on IS NOT NULL))
              )                                                                AS awaiting_count
            FROM users u WHERE u.id = ?
            """,
            (user_id,))

    def get_many(self, user_ids: list[int]) -> list[dict]:
        if not user_ids:
            return []
        return self.db.all(f"SELECT id, name, community FROM users WHERE id IN ({_placeholders(user_ids)})"
                           " ORDER BY name", list(user_ids))

    def get_with_stats(self, user_id: int) -> Optional[dict]:
        """A user plus their trust signals (activity, punctuality, ratings) in one query."""
        return self.db.one(
            f"""
            SELECT u.*,
              (SELECT COUNT(*) FROM items WHERE owner_id = u.id AND is_active = 1) AS items_listed,
              (SELECT COUNT(*) FROM borrow_requests r JOIN items i ON i.id = r.item_id
                 WHERE i.owner_id = u.id AND r.status = 'RETURNED')              AS times_lent,
              (SELECT COUNT(*) FROM borrow_requests
                 WHERE borrower_id = u.id AND status = 'RETURNED')              AS times_borrowed,
              (SELECT COUNT(*) FROM borrow_requests
                 WHERE borrower_id = u.id AND status = 'RETURNED'
                   AND returned_on > end_date)                                 AS late_returns,
              (SELECT COUNT(*) FROM borrow_requests
                 WHERE borrower_id = u.id AND status = 'RETURNED'
                   AND returned_on <= end_date)                                AS on_time_returns,
              (SELECT COALESCE(SUM(i.estimated_price), 0) FROM borrow_requests r
                 JOIN items i ON i.id = r.item_id
                 WHERE r.borrower_id = u.id AND r.status IN ('BORROWED', 'RETURNED')) AS money_saved,
              (SELECT COALESCE(SUM(i.estimated_price), 0) FROM borrow_requests r
                 JOIN items i ON i.id = r.item_id
                 WHERE i.owner_id = u.id AND r.status IN ('BORROWED', 'RETURNED'))   AS money_saved_for_others,
              (SELECT {_AVG_RATING} FROM reviews WHERE reviewee_id = u.id)     AS avg_rating,
              (SELECT COUNT(*) FROM reviews WHERE reviewee_id = u.id)          AS review_count
            FROM users u WHERE u.id = ?
            """,
            (user_id,))

    def trust_for(self, user_ids: list[int]) -> dict[int, dict]:
        """Borrowing track record for several users at once (shown on incoming requests)."""
        if not user_ids:
            return {}
        rows = self.db.all(
            f"""
            SELECT u.id,
              (SELECT COUNT(*) FROM borrow_requests WHERE borrower_id = u.id AND status = 'RETURNED'
                 AND returned_on <= end_date)                         AS on_time_returns,
              (SELECT COUNT(*) FROM borrow_requests WHERE borrower_id = u.id AND status = 'RETURNED'
                 AND returned_on > end_date)                          AS late_returns,
              (SELECT {_AVG_RATING} FROM reviews WHERE reviewee_id = u.id) AS avg_rating,
              (SELECT COUNT(*) FROM reviews WHERE reviewee_id = u.id)  AS review_count
            FROM users u WHERE u.id IN ({_placeholders(user_ids)})
            """, list(user_ids))
        return {row["id"]: row for row in rows}

    def community_savings(self) -> int:
        """Rupees saved by everyone borrowing instead of buying (impact counter)."""
        return self.db.scalar(
            """SELECT COALESCE(SUM(i.estimated_price), 0) AS total FROM borrow_requests r
               JOIN items i ON i.id = r.item_id WHERE r.status IN ('BORROWED', 'RETURNED')""") or 0

    def stats(self, user_id: int) -> Optional[dict]:
        return self.get_with_stats(user_id)


class PhotoRepository:
    """Item photos live in the database, so the app keeps no files on disk."""

    def __init__(self, db: Database):
        self.db = db

    def create(self, data: bytes) -> str:
        photo_id = uuid.uuid4().hex             # random: can't be guessed or enumerated
        self.db.execute("INSERT INTO photos (id, data) VALUES (?, ?)", (photo_id, data))
        return photo_id

    def get(self, photo_id: str) -> Optional[bytes]:
        row = self.db.one("SELECT data FROM photos WHERE id = ?", (photo_id,))
        return bytes(row["data"]) if row else None

    def delete(self, photo_id: Optional[str]) -> None:
        if photo_id:
            self.db.execute("DELETE FROM photos WHERE id = ?", (photo_id,))


class ItemRepository:
    def __init__(self, db: Database):
        self.db = db

    _SELECT = f"""
        SELECT i.*, u.name AS owner_name, u.community AS owner_community,
               (SELECT {_AVG_RATING} FROM reviews WHERE reviewee_id = i.owner_id) AS owner_rating,
               CASE WHEN EXISTS (SELECT 1 FROM borrow_requests r
                                 WHERE r.item_id = i.id AND r.status = 'BORROWED')
                    THEN 1 ELSE 0 END AS is_lent_out
        FROM items i JOIN users u ON u.id = i.owner_id
    """

    def create(self, owner_id: int, data: dict, photo_id: Optional[str] = None) -> int:
        return self.db.scalar(
            """INSERT INTO items (owner_id, title, description, category, condition, max_days,
                                  estimated_price, photo_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?) RETURNING id""",
            (owner_id, data["title"], data["description"], data["category"],
             data["condition"], data["max_days"], data.get("estimated_price"), photo_id))

    def update(self, item_id: int, data: dict) -> None:
        self.db.execute(
            """UPDATE items SET title = ?, description = ?, category = ?, condition = ?, max_days = ?,
                                estimated_price = ?
               WHERE id = ?""",
            (data["title"], data["description"], data["category"], data["condition"],
             data["max_days"], data.get("estimated_price"), item_id))

    def set_photo(self, item_id: int, photo_id: Optional[str]) -> None:
        self.db.execute("UPDATE items SET photo_id = ? WHERE id = ?", (photo_id, item_id))

    def set_active(self, item_id: int, active: bool) -> None:
        self.db.execute("UPDATE items SET is_active = ? WHERE id = ?", (int(active), item_id))

    def get(self, item_id: int) -> Optional[dict]:
        return self.db.one(self._SELECT + " WHERE i.id = ?", (item_id,))

    def search(self, query: str = "", category: str = "", community: str = "",
               available_only: bool = False) -> list[dict]:
        sql = self._SELECT + " WHERE i.is_active = 1"
        params: list = []
        if query:
            # LOWER() on both sides: case-insensitive on PostgreSQL and SQLite alike.
            sql += " AND (LOWER(i.title) LIKE ? OR LOWER(i.description) LIKE ?)"
            pattern = f"%{query.lower()}%"
            params += [pattern, pattern]
        if category:
            sql += " AND i.category = ?"
            params.append(category)
        if community:
            sql += " AND u.community = ?"
            params.append(community)
        if available_only:
            sql += (" AND NOT EXISTS (SELECT 1 FROM borrow_requests r"
                    " WHERE r.item_id = i.id AND r.status = 'BORROWED')")
        sql += " ORDER BY i.created_at DESC, i.id DESC"
        return self.db.all(sql, params)

    def by_owner(self, owner_id: int) -> list[dict]:
        return self.db.all(
            self._SELECT + " WHERE i.owner_id = ? ORDER BY i.is_active DESC, i.created_at DESC, i.id DESC",
            (owner_id,))

    def communities(self) -> list[str]:
        return [r["community"] for r in self.db.all("SELECT DISTINCT community FROM users ORDER BY community")]


class BorrowRequestRepository:
    def __init__(self, db: Database):
        self.db = db

    _SELECT = """
        SELECT r.*, i.title AS item_title, i.category AS item_category, i.photo_id AS item_photo_id,
               i.owner_id, o.name AS owner_name, o.email AS owner_email,
               b.name AS borrower_name, b.email AS borrower_email
        FROM borrow_requests r
        JOIN items i ON i.id = r.item_id
        JOIN users o ON o.id = i.owner_id
        JOIN users b ON b.id = r.borrower_id
    """

    # An item that is out and overdue stays occupied until it is actually returned,
    # so a BORROWED loan's effective end date is never earlier than today.
    _EFFECTIVE_END = "(CASE WHEN r.status = 'BORROWED' AND r.end_date < ? THEN ? ELSE r.end_date END)"

    def create(self, item_id: int, borrower_id: int, start: str, end: str,
               message: str, status: str) -> int:
        return self.db.scalar(
            """INSERT INTO borrow_requests (item_id, borrower_id, start_date, end_date, message, status)
               VALUES (?, ?, ?, ?, ?, ?) RETURNING id""",
            (item_id, borrower_id, start, end, message, status))

    def get(self, request_id: int) -> Optional[dict]:
        return self.db.one(self._SELECT + " WHERE r.id = ?", (request_id,))

    def update_status(self, request_id: int, expected: str, new: str,
                      returned_on: Optional[str] = None) -> bool:
        """Optimistic update: only succeeds if nobody changed the status meanwhile.

        A request for more time that is still open is dropped once the loan ends.
        """
        ended = new in ("RETURNED", "CANCELLED", "REJECTED")
        drop_extension = ", extension_until = NULL, extension_note = ''" if ended else ""
        cur = self.db.execute(
            f"""UPDATE borrow_requests
               SET status = ?, returned_on = COALESCE(?, returned_on), updated_at = ?{drop_extension}
               WHERE id = ? AND status = ?""",
            (new, returned_on, utc_now(), request_id, expected))
        return cur.rowcount == 1

    def ask_for_extension(self, request_id: int, status: str, until: str, note: str) -> bool:
        cur = self.db.execute(
            """UPDATE borrow_requests SET extension_until = ?, extension_note = ?, updated_at = ?
               WHERE id = ? AND status = ? AND extension_until IS NULL""",
            (until, note, utc_now(), request_id, status))
        return cur.rowcount == 1

    def answer_extension(self, request_id: int, status: str, until: str, approve: bool) -> bool:
        """Approve (move the return date) or decline (keep it); either way the ask is closed."""
        new_end = "end_date = extension_until, " if approve else ""
        cur = self.db.execute(
            f"""UPDATE borrow_requests
                SET {new_end}extension_until = NULL, extension_note = '', updated_at = ?
                WHERE id = ? AND status = ? AND extension_until = ?""",
            (utc_now(), request_id, status, until))
        return cur.rowcount == 1

    def set_handover_code(self, request_id: int, code: str) -> None:
        self.db.execute("UPDATE borrow_requests SET handover_code = ?, handover_attempts = 0 WHERE id = ?",
                        (code, request_id))

    def count_wrong_code(self, request_id: int) -> int:
        """Record a wrong handover code; returns how many wrong tries there have been."""
        return self.db.scalar(
            """UPDATE borrow_requests SET handover_attempts = handover_attempts + 1
               WHERE id = ? RETURNING handover_attempts""", (request_id,))

    def bookings_for_items(self, item_ids: list[int], today: str) -> dict[int, list[dict]]:
        """Approved / out loans that end today or later, grouped by item (for 'Free from')."""
        if not item_ids:
            return {}
        rows = self.db.all(
            f"""SELECT r.item_id, r.start_date, r.end_date, r.status FROM borrow_requests r
                WHERE r.item_id IN ({_placeholders(item_ids)})
                  AND r.status IN ('APPROVED', 'BORROWED')
                  AND (r.end_date >= ? OR r.status = 'BORROWED')
                ORDER BY r.start_date""", [*item_ids, today])
        grouped: dict[int, list[dict]] = {}
        for row in rows:
            grouped.setdefault(row["item_id"], []).append(row)
        return grouped

    def report_return(self, request_id: int, on: str) -> bool:
        cur = self.db.execute(
            """UPDATE borrow_requests SET return_reported_on = ?, updated_at = ?
               WHERE id = ? AND status = 'BORROWED' AND return_reported_on IS NULL""",
            (on, utc_now(), request_id))
        return cur.rowcount == 1

    def active_for_user(self, user_id: int) -> list[dict]:
        """Loans the user is part of that are booked or out right now, soonest due first."""
        return self.db.all(
            self._SELECT + " WHERE (i.owner_id = ? OR r.borrower_id = ?)"
                           " AND r.status IN ('APPROVED', 'BORROWED') ORDER BY r.end_date, r.id",
            (user_id, user_id))

    def find_overlapping(self, item_id: int, start: str, end: str, statuses, today: str,
                         exclude_id: Optional[int] = None) -> list[dict]:
        # Two inclusive ranges overlap when each starts on/before the other ends.
        sql = (self._SELECT + f" WHERE r.item_id = ? AND r.status IN ({_placeholders(statuses)})"
               f" AND r.start_date <= ? AND {self._EFFECTIVE_END} >= ?")
        params = [item_id, *statuses, end, today, today, start]
        if exclude_id is not None:
            sql += " AND r.id <> ?"
            params.append(exclude_id)
        return self.db.all(sql, params)

    def has_pending(self, item_id: int, borrower_id: int) -> bool:
        return self.db.one(
            "SELECT 1 AS hit FROM borrow_requests WHERE item_id = ? AND borrower_id = ? AND status = 'PENDING'",
            (item_id, borrower_id)) is not None

    def upcoming_bookings(self, item_id: int, today: str) -> list[dict]:
        rows = self.db.all(
            self._SELECT + f" WHERE r.item_id = ? AND r.status IN ({_placeholders(BLOCKING_STATUSES)})"
                           " AND (r.end_date >= ? OR r.status = 'BORROWED') ORDER BY r.start_date",
            (item_id, *BLOCKING_STATUSES, today))
        for row in rows:
            row["is_overdue"] = row["status"] == "BORROWED" and row["end_date"] < today
        return rows

    def incoming(self, owner_id: int) -> list[dict]:
        return self.db.all(self._SELECT + " WHERE i.owner_id = ? ORDER BY r.updated_at DESC, r.id DESC",
                           (owner_id,))

    def outgoing(self, borrower_id: int) -> list[dict]:
        return self.db.all(self._SELECT + " WHERE r.borrower_id = ? ORDER BY r.updated_at DESC, r.id DESC",
                           (borrower_id,))


class ReviewRepository:
    def __init__(self, db: Database):
        self.db = db

    def create(self, request_id: int, reviewer_id: int, reviewee_id: int,
               rating: int, comment: str) -> int:
        return self.db.scalar(
            """INSERT INTO reviews (request_id, reviewer_id, reviewee_id, rating, comment)
               VALUES (?, ?, ?, ?, ?) RETURNING id""",
            (request_id, reviewer_id, reviewee_id, rating, comment))

    def exists(self, request_id: int, reviewer_id: int) -> bool:
        return self.db.one("SELECT 1 AS hit FROM reviews WHERE request_id = ? AND reviewer_id = ?",
                           (request_id, reviewer_id)) is not None

    def reviewed_request_ids(self, reviewer_id: int) -> set[int]:
        rows = self.db.all("SELECT request_id FROM reviews WHERE reviewer_id = ?", (reviewer_id,))
        return {r["request_id"] for r in rows}

    def for_user(self, user_id: int) -> list[dict]:
        return self.db.all(
            """SELECT rv.*, u.name AS reviewer_name FROM reviews rv
               JOIN users u ON u.id = rv.reviewer_id
               WHERE rv.reviewee_id = ? ORDER BY rv.created_at DESC, rv.id DESC""",
            (user_id,))


class NotificationRepository:
    def __init__(self, db: Database):
        self.db = db

    def create(self, user_id: int, message: str, link: str = "") -> int:
        return self.db.scalar(
            "INSERT INTO notifications (user_id, message, link) VALUES (?, ?, ?) RETURNING id",
            (user_id, message, link))

    def for_user(self, user_id: int, limit: int = 50) -> list[dict]:
        return self.db.all("SELECT * FROM notifications WHERE user_id = ? ORDER BY id DESC LIMIT ?",
                           (user_id, limit))

    def mark_all_read(self, user_id: int) -> None:
        self.db.execute("UPDATE notifications SET is_read = 1 WHERE user_id = ?", (user_id,))


class WantRepository:
    """The "I need this" board: requests for things nobody has listed yet."""

    def __init__(self, db: Database):
        self.db = db

    _SELECT = """
        SELECT w.*, u.name AS user_name, u.email AS user_email, u.community AS user_community,
               (SELECT COUNT(*) FROM want_offers o WHERE o.want_id = w.id) AS offer_count
        FROM wants w JOIN users u ON u.id = w.user_id
    """

    def create(self, user_id: int, title: str, details: str, category: str, needed_by) -> int:
        return self.db.scalar(
            """INSERT INTO wants (user_id, title, details, category, needed_by)
               VALUES (?, ?, ?, ?, ?) RETURNING id""",
            (user_id, title, details, category, needed_by))

    def get(self, want_id: int) -> Optional[dict]:
        return self.db.one(self._SELECT + " WHERE w.id = ?", (want_id,))

    def open_wants(self, category: str = "") -> list[dict]:
        sql, params = self._SELECT + " WHERE w.is_open = 1", []
        if category:
            sql += " AND w.category = ?"
            params.append(category)
        return self.db.all(sql + " ORDER BY w.created_at DESC, w.id DESC", params)

    def by_user(self, user_id: int) -> list[dict]:
        return self.db.all(self._SELECT + " WHERE w.user_id = ? ORDER BY w.is_open DESC, w.created_at DESC",
                           (user_id,))

    def close(self, want_id: int) -> None:
        self.db.execute("UPDATE wants SET is_open = 0 WHERE id = ?", (want_id,))

    def add_offer(self, want_id: int, user_id: int, item_id: Optional[int], message: str) -> int:
        return self.db.scalar(
            """INSERT INTO want_offers (want_id, user_id, item_id, message)
               VALUES (?, ?, ?, ?) RETURNING id""", (want_id, user_id, item_id, message))

    def has_offered(self, want_id: int, user_id: int) -> bool:
        return self.db.one("SELECT 1 AS hit FROM want_offers WHERE want_id = ? AND user_id = ?",
                           (want_id, user_id)) is not None

    def offers(self, want_id: int) -> list[dict]:
        return self.db.all(
            """SELECT o.*, u.name AS user_name, u.email AS user_email, u.community AS user_community,
                      i.title AS item_title, i.photo_id AS item_photo_id, i.category AS item_category
               FROM want_offers o JOIN users u ON u.id = o.user_id
               LEFT JOIN items i ON i.id = o.item_id
               WHERE o.want_id = ? ORDER BY o.created_at, o.id""", (want_id,))
