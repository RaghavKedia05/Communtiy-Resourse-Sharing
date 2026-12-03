-- ShareCircle schema for PostgreSQL.
-- Dates are ISO text (YYYY-MM-DD) and timestamps are UTC text (YYYY-MM-DD HH:MM:SS)
-- so the same queries and comparisons work on SQLite for local development.

CREATE TABLE IF NOT EXISTS users (
    id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name          TEXT NOT NULL,
    email         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    community     TEXT NOT NULL,
    created_at    TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')
);

CREATE TABLE IF NOT EXISTS photos (
    id         TEXT PRIMARY KEY,                -- random, unguessable key
    data       BYTEA NOT NULL,                  -- resized JPEG, metadata stripped
    created_at TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')
);

CREATE TABLE IF NOT EXISTS items (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    owner_id    BIGINT  NOT NULL REFERENCES users(id),
    title       TEXT    NOT NULL,
    description TEXT    NOT NULL DEFAULT '',
    category    TEXT    NOT NULL,
    condition   TEXT    NOT NULL,
    max_days    INTEGER NOT NULL DEFAULT 7,
    photo_id    TEXT    REFERENCES photos(id) ON DELETE SET NULL,
    is_active   INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT    NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')
);

CREATE TABLE IF NOT EXISTS borrow_requests (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    item_id     BIGINT NOT NULL REFERENCES items(id),
    borrower_id BIGINT NOT NULL REFERENCES users(id),
    start_date  TEXT   NOT NULL,
    end_date    TEXT   NOT NULL,
    message     TEXT   NOT NULL DEFAULT '',
    status      TEXT   NOT NULL,
    returned_on TEXT,
    created_at  TEXT   NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS'),
    updated_at  TEXT   NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')
);

CREATE TABLE IF NOT EXISTS reviews (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    request_id  BIGINT  NOT NULL REFERENCES borrow_requests(id),
    reviewer_id BIGINT  NOT NULL REFERENCES users(id),
    reviewee_id BIGINT  NOT NULL REFERENCES users(id),
    rating      INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
    comment     TEXT    NOT NULL DEFAULT '',
    created_at  TEXT    NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS'),
    UNIQUE (request_id, reviewer_id)
);

CREATE TABLE IF NOT EXISTS notifications (
    id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id    BIGINT  NOT NULL REFERENCES users(id),
    message    TEXT    NOT NULL,
    link       TEXT    NOT NULL DEFAULT '',
    is_read    INTEGER NOT NULL DEFAULT 0,
    created_at TEXT    NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')
);

CREATE INDEX IF NOT EXISTS idx_items_owner        ON items(owner_id);
CREATE INDEX IF NOT EXISTS idx_requests_item      ON borrow_requests(item_id, status);
CREATE INDEX IF NOT EXISTS idx_requests_borrower  ON borrow_requests(borrower_id);
CREATE INDEX IF NOT EXISTS idx_notifications_user ON notifications(user_id, is_read);
-- Ratings are looked up for every item card and profile, so these keep them fast.
CREATE INDEX IF NOT EXISTS idx_reviews_reviewee ON reviews(reviewee_id);
CREATE INDEX IF NOT EXISTS idx_reviews_reviewer ON reviews(reviewer_id)
