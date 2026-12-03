"""Database access for PostgreSQL (production) and SQLite (zero-setup local runs).

`Database` is a thin Adapter over the two drivers so repositories can be written
once: they use `?` placeholders and plain dict rows, and wrap writes in
`with db.transaction():`. Choose the database with one setting:

    DATABASE_URL=postgresql://user:pass@host:5432/dbname   -> PostgreSQL
    DATABASE=path/to/file.db (or unset)                    -> SQLite

Each HTTP request borrows one connection (stored on flask.g). For PostgreSQL the
connections come from a per-process pool: opening a new encrypted connection to a
hosted database costs 100-300 ms, so reusing them makes every page much faster.
"""

import atexit
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from flask import current_app, g

SCHEMA_DIR = Path(__file__).parent
TABLES_IN_DROP_ORDER = ("want_offers", "wants", "notifications", "reviews", "borrow_requests",
                        "items", "photos", "users")

# Columns added after the first release: (table, column, definition). Applied on
# start-up to databases that don't have them yet, so live data is kept.
ADDED_COLUMNS = (
    ("items", "photo_id", "TEXT REFERENCES photos(id) ON DELETE SET NULL"),
    ("borrow_requests", "return_reported_on", "TEXT"),
    ("borrow_requests", "extension_until", "TEXT"),
    ("borrow_requests", "extension_note", "TEXT NOT NULL DEFAULT ''"),
    ("borrow_requests", "handover_code", "TEXT"),
    ("borrow_requests", "handover_attempts", "INTEGER NOT NULL DEFAULT 0"),
    ("items", "estimated_price", "INTEGER"),
)

POOL_MAX_SIZE = int(os.environ.get("DB_POOL_SIZE", "5"))   # per gunicorn worker process
POOL_MAX_IDLE_SECONDS = 240     # drop idle connections before hosted DBs (e.g. Neon) cut them
RECHECK_AFTER_SECONDS = 30      # a connection used more recently than this is trusted as-is

_pools: dict = {}
_pools_lock = threading.Lock()
_last_used: dict[int, float] = {}   # id(connection) -> when it was last returned to the pool


def is_postgres_url(url: str) -> bool:
    return url.startswith(("postgres://", "postgresql://"))


def _postgres_options() -> dict:
    from psycopg.rows import dict_row
    # autocommit: reads run on their own; writes use explicit transaction() blocks.
    return {"autocommit": True, "row_factory": dict_row}


def _check_if_stale(conn) -> None:
    """Ping a pooled connection before reuse, but only if it sat idle for a while.

    Pinging costs a network round trip, so connections in steady use skip it. One
    that was idle may have been closed by the server (hosted databases do this when
    they sleep); the pool then replaces it instead of the page failing.
    """
    if time.monotonic() - _last_used.get(id(conn), 0.0) > RECHECK_AFTER_SECONDS:
        conn.execute("SELECT 1")


def _pool_for(url: str):
    """One connection pool per database URL per process, created on first use."""
    with _pools_lock:
        pool = _pools.get(url)
        if pool is None:
            from psycopg_pool import ConnectionPool
            pool = ConnectionPool(
                url, min_size=1, max_size=POOL_MAX_SIZE, kwargs=_postgres_options(),
                max_idle=POOL_MAX_IDLE_SECONDS,
                check=_check_if_stale,                   # replace connections the server dropped
                name="sharecircle", open=True)
            _pools[url] = pool
        return pool


@atexit.register
def close_pools() -> None:
    """Close pooled connections cleanly when the process exits."""
    with _pools_lock:
        while _pools:
            _pools.popitem()[1].close()


class Database:
    def __init__(self, raw, dialect: str, pool=None):
        self.raw = raw
        self.dialect = dialect
        self.pool = pool
        self.query_count = 0            # reported in the Server-Timing header
        self.query_seconds = 0.0

    @classmethod
    def connect(cls, url: str, pooled: bool = False) -> "Database":
        if is_postgres_url(url):
            if pooled:
                pool = _pool_for(url)
                return cls(pool.getconn(), "postgres", pool)
            import psycopg                      # only needed when PostgreSQL is used
            return cls(psycopg.connect(url, **_postgres_options()), "postgres")
        raw = sqlite3.connect(url.removeprefix("sqlite:///"))
        raw.row_factory = sqlite3.Row
        raw.execute("PRAGMA foreign_keys = ON")
        return cls(raw, "sqlite")

    # ---- queries ---------------------------------------------------------
    def execute(self, sql: str, params=()):
        if self.dialect == "postgres":
            sql = sql.replace("?", "%s")        # psycopg uses %s placeholders
        started = time.perf_counter()
        try:
            return self.raw.execute(sql, tuple(params))
        finally:
            self.query_count += 1
            self.query_seconds += time.perf_counter() - started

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
        if self.pool is not None:
            _last_used[id(self.raw)] = time.monotonic()
            self.pool.putconn(self.raw)         # back to the pool for the next request
        else:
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
        for table, column, definition in ADDED_COLUMNS:
            if self.dialect == "postgres":
                self.raw.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {definition}")
                continue
            existing = {row["name"] for row in self.raw.execute(f"PRAGMA table_info({table})")}
            if column not in existing:
                self.raw.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def _split_sql(script: str) -> list[str]:
    lines = [line for line in script.splitlines() if not line.strip().startswith("--")]
    return [s.strip() for s in "\n".join(lines).split(";") if s.strip()]


def get_db() -> Database:
    if "db" not in g:
        g.db = Database.connect(current_app.config["DATABASE"], pooled=True)
    return g.db


def close_db(_exc=None) -> None:
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()
