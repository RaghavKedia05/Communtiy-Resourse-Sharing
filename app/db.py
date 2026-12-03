"""Database access for PostgreSQL (production) and SQLite (zero-setup local runs).

`Database` is a thin Adapter over the two drivers so repositories can be written
once: they use `?` placeholders and plain dict rows, and wrap writes in
`with db.transaction():`. Choose the database with one setting:

    DATABASE_URL=postgresql://user:pass@host:5432/dbname   -> PostgreSQL
    DATABASE=path/to/file.db (or unset)                    -> SQLite

One connection per HTTP request (stored on flask.g) - no global Singleton,
so tests can point each app instance at its own database.
"""

import sqlite3
from contextlib import contextmanager
from pathlib import Path

from flask import current_app, g

SCHEMA_DIR = Path(__file__).parent
TABLES_IN_DROP_ORDER = ("notifications", "reviews", "borrow_requests", "items", "photos", "users")


def is_postgres_url(url: str) -> bool:
    return url.startswith(("postgres://", "postgresql://"))


class Database:
    def __init__(self, raw, dialect: str):
        self.raw = raw
        self.dialect = dialect

    @classmethod
    def connect(cls, url: str) -> "Database":
        if is_postgres_url(url):
            import psycopg                      # only needed when PostgreSQL is used
            from psycopg.rows import dict_row
            # autocommit: reads run on their own; writes use explicit transaction() blocks.
            raw = psycopg.connect(url, autocommit=True, row_factory=dict_row)
            return cls(raw, "postgres")
        raw = sqlite3.connect(url.removeprefix("sqlite:///"))
        raw.row_factory = sqlite3.Row
        raw.execute("PRAGMA foreign_keys = ON")
        return cls(raw, "sqlite")

    # ---- queries ---------------------------------------------------------
    def execute(self, sql: str, params=()):
        if self.dialect == "postgres":
            sql = sql.replace("?", "%s")        # psycopg uses %s placeholders
        return self.raw.execute(sql, tuple(params))

    def one(self, sql: str, params=()) -> dict | None:
        # fetchall() so the statement always runs to completion (matters for INSERT ... RETURNING).
        rows = self.execute(sql, params).fetchall()
        return dict(rows[0]) if rows else None

    def all(self, sql: str, params=()) -> list[dict]:
        return [dict(r) for r in self.execute(sql, params).fetchall()]

    def scalar(self, sql: str, params=()):
        row = self.one(sql, params)
        return next(iter(row.values())) if row else None

    @contextmanager
    def transaction(self):
        """Commit everything inside the block together, or roll it all back."""
        if self.dialect == "postgres":
            with self.raw.transaction():
                yield self
        else:
            with self.raw:
                yield self

    def close(self) -> None:
        self.raw.close()

    # ---- schema ----------------------------------------------------------
    def init_schema(self) -> None:
        script = (SCHEMA_DIR / f"schema_{self.dialect}.sql").read_text(encoding="utf-8")
        with self.transaction():
            for statement in _split_sql(script):
                self.raw.execute(statement)
            self._migrate()

    def drop_all(self) -> None:
        """Delete every table (used by `seed.py --reset` and tests)."""
        cascade = " CASCADE" if self.dialect == "postgres" else ""
        with self.transaction():
            for table in TABLES_IN_DROP_ORDER:
                self.raw.execute(f"DROP TABLE IF EXISTS {table}{cascade}")

    def _migrate(self) -> None:
        """Bring databases created by older versions up to date (keeps their data)."""
        if self.dialect == "postgres":
            self.raw.execute("ALTER TABLE items ADD COLUMN IF NOT EXISTS "
                             "photo_id TEXT REFERENCES photos(id) ON DELETE SET NULL")
            return
        columns = {row["name"] for row in self.raw.execute("PRAGMA table_info(items)")}
        if "photo_id" not in columns:
            self.raw.execute("ALTER TABLE items ADD COLUMN photo_id TEXT "
                             "REFERENCES photos(id) ON DELETE SET NULL")


def _split_sql(script: str) -> list[str]:
    lines = [line for line in script.splitlines() if not line.strip().startswith("--")]
    return [s.strip() for s in "\n".join(lines).split(";") if s.strip()]


def get_db() -> Database:
    if "db" not in g:
        g.db = Database.connect(current_app.config["DATABASE"])
    return g.db


def close_db(_exc=None) -> None:
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()
