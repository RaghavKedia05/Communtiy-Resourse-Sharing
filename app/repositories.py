"""Data-access layer (Repository pattern).

All SQL lives here. Services work with plain dicts and never build queries,
so swapping SQLite for PostgreSQL only touches this file.
Repositories never commit - the service decides the transaction boundary.
"""

import sqlite3
from typing import Optional

from .models import BLOCKING_STATUSES


def _row(row: Optional[sqlite3.Row]) -> Optional[dict]:
    return dict(row) if row is not None else None


def _rows(rows) -> list[dict]:
    return [dict(r) for r in rows]


class UserRepository:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def create(self, name: str, email: str, password_hash: str, community: str) -> int:
        cur = self.conn.execute(
            "INSERT INTO users (name, email, password_hash, community) VALUES (?, ?, ?, ?)",
            (name, email, password_hash, community),
        )
        return cur.lastrowid

    def get(self, user_id: int) -> Optional[dict]:
        return _row(self.conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone())

    def get_by_email(self, email: str) -> Optional[dict]:
        return _row(self.conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone())

    def stats(self, user_id: int) -> dict:
        """Trust signals shown on profiles: activity, punctuality and ratings."""
        row = self.conn.execute(
            """
            SELECT
              (SELECT COUNT(*) FROM items WHERE owner_id = :u AND is_active = 1) AS items_listed,
              (SELECT COUNT(*) FROM borrow_requests r JOIN items i ON i.id = r.item_id
                 WHERE i.owner_id = :u AND r.status = 'RETURNED')               AS times_lent,
              (SELECT COUNT(*) FROM borrow_requests
                 WHERE borrower_id = :u AND status = 'RETURNED')               AS times_borrowed,
              (SELECT COUNT(*) FROM borrow_requests
                 WHERE borrower_id = :u AND status = 'RETURNED'
                   AND returned_on > end_date)                                AS late_returns,
              (SELECT ROUND(AVG(rating), 1) FROM reviews WHERE reviewee_id = :u) AS avg_rating,
              (SELECT COUNT(*) FROM reviews WHERE reviewee_id = :u)            AS review_count
            """,
            {"u": user_id},
        ).fetchone()
        return dict(row)


class ItemRepository:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    _SELECT = """
        SELECT i.*, u.name AS owner_name, u.community AS owner_community,
               EXISTS (SELECT 1 FROM borrow_requests r
                       WHERE r.item_id = i.id AND r.status = 'BORROWED') AS is_lent_out
        FROM items i JOIN users u ON u.id = i.owner_id
    """

    def create(self, owner_id: int, data: dict) -> int:
        cur = self.conn.execute(
            """INSERT INTO items (owner_id, title, description, category, condition, max_days)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (owner_id, data["title"], data["description"], data["category"],
             data["condition"], data["max_days"]),
        )
        return cur.lastrowid

    def update(self, item_id: int, data: dict) -> None:
        self.conn.execute(
            """UPDATE items SET title = ?, description = ?, category = ?, condition = ?, max_days = ?
               WHERE id = ?""",
            (data["title"], data["description"], data["category"], data["condition"],
             data["max_days"], item_id),
        )

    def set_active(self, item_id: int, active: bool) -> None:
        self.conn.execute("UPDATE items SET is_active = ? WHERE id = ?", (int(active), item_id))

    def get(self, item_id: int) -> Optional[dict]:
        return _row(self.conn.execute(self._SELECT + " WHERE i.id = ?", (item_id,)).fetchone())

    def search(self, query: str = "", category: str = "", community: str = "",
               available_only: bool = False) -> list[dict]:
        sql = self._SELECT + " WHERE i.is_active = 1"
        params: list = []
        if query:
            sql += " AND (i.title LIKE ? OR i.description LIKE ?)"
            params += [f"%{query}%", f"%{query}%"]
        if category:
            sql += " AND i.category = ?"
            params.append(category)
        if community:
            sql += " AND u.community = ?"
            params.append(community)
        if available_only:
            sql += " AND NOT EXISTS (SELECT 1 FROM borrow_requests r WHERE r.item_id = i.id AND r.status = 'BORROWED')"
        sql += " ORDER BY i.created_at DESC, i.id DESC"
        return _rows(self.conn.execute(sql, params).fetchall())

    def by_owner(self, owner_id: int) -> list[dict]:
        sql = self._SELECT + " WHERE i.owner_id = ? ORDER BY i.is_active DESC, i.created_at DESC"
        return _rows(self.conn.execute(sql, (owner_id,)).fetchall())

    def communities(self) -> list[str]:
        rows = self.conn.execute("SELECT DISTINCT community FROM users ORDER BY community").fetchall()
        return [r["community"] for r in rows]


class BorrowRequestRepository:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    _SELECT = """
        SELECT r.*, i.title AS item_title, i.owner_id,
               o.name AS owner_name, b.name AS borrower_name
        FROM borrow_requests r
        JOIN items i ON i.id = r.item_id
        JOIN users o ON o.id = i.owner_id
        JOIN users b ON b.id = r.borrower_id
    """

    def create(self, item_id: int, borrower_id: int, start: str, end: str,
               message: str, status: str) -> int:
        cur = self.conn.execute(
            """INSERT INTO borrow_requests (item_id, borrower_id, start_date, end_date, message, status)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (item_id, borrower_id, start, end, message, status),
        )
        return cur.lastrowid

    def get(self, request_id: int) -> Optional[dict]:
        return _row(self.conn.execute(self._SELECT + " WHERE r.id = ?", (request_id,)).fetchone())

    def update_status(self, request_id: int, expected: str, new: str,
                      returned_on: Optional[str] = None) -> bool:
        """Optimistic update: only succeeds if nobody changed the status meanwhile."""
        cur = self.conn.execute(
            """UPDATE borrow_requests
               SET status = ?, returned_on = COALESCE(?, returned_on), updated_at = datetime('now')
               WHERE id = ? AND status = ?""",
            (new, returned_on, request_id, expected),
        )
        return cur.rowcount == 1

    # An item that is out and overdue stays occupied until it is actually returned,
    # so a BORROWED loan's effective end date is never earlier than today.
    _EFFECTIVE_END = "(CASE WHEN r.status = 'BORROWED' AND r.end_date < ? THEN ? ELSE r.end_date END)"

    def find_overlapping(self, item_id: int, start: str, end: str, statuses, today: str,
                         exclude_id: Optional[int] = None) -> list[dict]:
        # Two inclusive ranges overlap when each starts on/before the other ends.
        placeholders = ",".join("?" * len(statuses))
        sql = (self._SELECT + f" WHERE r.item_id = ? AND r.status IN ({placeholders})"
               f" AND r.start_date <= ? AND {self._EFFECTIVE_END} >= ?")
        params = [item_id, *statuses, end, today, today, start]
        if exclude_id is not None:
            sql += " AND r.id != ?"
            params.append(exclude_id)
        return _rows(self.conn.execute(sql, params).fetchall())

    def has_pending(self, item_id: int, borrower_id: int) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM borrow_requests WHERE item_id = ? AND borrower_id = ? AND status = 'PENDING'",
            (item_id, borrower_id),
        ).fetchone()
        return row is not None

    def upcoming_bookings(self, item_id: int, today: str) -> list[dict]:
        placeholders = ",".join("?" * len(BLOCKING_STATUSES))
        sql = (self._SELECT + f" WHERE r.item_id = ? AND r.status IN ({placeholders})"
               " AND (r.end_date >= ? OR r.status = 'BORROWED') ORDER BY r.start_date")
        rows = _rows(self.conn.execute(sql, (item_id, *BLOCKING_STATUSES, today)).fetchall())
        for row in rows:
            row["is_overdue"] = row["status"] == "BORROWED" and row["end_date"] < today
        return rows

    def incoming(self, owner_id: int) -> list[dict]:
        return _rows(self.conn.execute(
            self._SELECT + " WHERE i.owner_id = ? ORDER BY r.updated_at DESC, r.id DESC", (owner_id,)
        ).fetchall())

    def outgoing(self, borrower_id: int) -> list[dict]:
        return _rows(self.conn.execute(
            self._SELECT + " WHERE r.borrower_id = ? ORDER BY r.updated_at DESC, r.id DESC", (borrower_id,)
        ).fetchall())


class ReviewRepository:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def create(self, request_id: int, reviewer_id: int, reviewee_id: int,
               rating: int, comment: str) -> int:
        cur = self.conn.execute(
            """INSERT INTO reviews (request_id, reviewer_id, reviewee_id, rating, comment)
               VALUES (?, ?, ?, ?, ?)""",
            (request_id, reviewer_id, reviewee_id, rating, comment),
        )
        return cur.lastrowid

    def exists(self, request_id: int, reviewer_id: int) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM reviews WHERE request_id = ? AND reviewer_id = ?", (request_id, reviewer_id)
        ).fetchone()
        return row is not None

    def reviewed_request_ids(self, reviewer_id: int) -> set[int]:
        rows = self.conn.execute(
            "SELECT request_id FROM reviews WHERE reviewer_id = ?", (reviewer_id,)
        ).fetchall()
        return {r["request_id"] for r in rows}

    def for_user(self, user_id: int) -> list[dict]:
        return _rows(self.conn.execute(
            """SELECT rv.*, u.name AS reviewer_name FROM reviews rv
               JOIN users u ON u.id = rv.reviewer_id
               WHERE rv.reviewee_id = ? ORDER BY rv.created_at DESC, rv.id DESC""",
            (user_id,),
        ).fetchall())


class NotificationRepository:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def create(self, user_id: int, message: str, link: str = "") -> int:
        cur = self.conn.execute(
            "INSERT INTO notifications (user_id, message, link) VALUES (?, ?, ?)",
            (user_id, message, link),
        )
        return cur.lastrowid

    def for_user(self, user_id: int, limit: int = 50) -> list[dict]:
        return _rows(self.conn.execute(
            "SELECT * FROM notifications WHERE user_id = ? ORDER BY id DESC LIMIT ?", (user_id, limit)
        ).fetchall())

    def unread_count(self, user_id: int) -> int:
        return self.conn.execute(
            "SELECT COUNT(*) FROM notifications WHERE user_id = ? AND is_read = 0", (user_id,)
        ).fetchone()[0]

    def mark_all_read(self, user_id: int) -> None:
        self.conn.execute("UPDATE notifications SET is_read = 1 WHERE user_id = ?", (user_id,))
