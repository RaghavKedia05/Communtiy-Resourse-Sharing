# ShareCircle: Design & Interview Notes

## 1. Understanding the problem

**Users:** students and residents in one community (a hostel, an apartment block).
Every user can be both a **lender** (owner) and a **borrower**.

**Why people don't share today, and how the app answers each reason:**

| Barrier | Feature that addresses it |
|---|---|
| "I don't know who has what" | Searchable catalogue with category, community and *available now* filters |
| "I'm afraid it won't come back" | Owner approval, owner-set max loan length, overdue flag, late-return count on profiles |
| "I don't know this person" | Two-way ratings + public trust stats (times lent/borrowed, late returns) |
| "Coordinating is a hassle" | One clear lifecycle with notifications at every step |
| "Two people asked for the same dates" | Date-range booking with overlap checks and automatic decline of clashes |

**Core entities**

```
User 1──* Item 1──* BorrowRequest *──1 User (borrower)
                         │
                         ├──* Review       (max one per party per loan)
User 1──* Notification
```

**Assumptions** are listed in the README (in-person hand-over, owner confirms return, no payments,
free-text community, day-based inclusive dates).

## 2. Architecture

A **layered monolith**: one deployable Flask app, split into layers that only talk downward.

```
Browser ──HTTP──▶ routes/      (controllers: parse form, call service, render template)
                     │
                     ▼
                  services/    (business rules, validation, transactions)
                     │  ├── state_machine.py  (which status changes are legal)
                     │  └── events.py ──▶ listeners.py (side effects, e.g. notifications)
                     ▼
                  repositories.py (all SQL)
                     │
                     ▼
               db.Database (Adapter) ──▶ PostgreSQL (production) / SQLite (local, tests)
```

**Why this shape:** the problem is small (one community, a handful of entities), so microservices
or an SPA + API would add moving parts without adding value. Layers still give us clear places
for each kind of code, which is what makes it easy to test and change.

**A request through the system (approving a loan):**

1. `POST /requests/7/approve` hits `routes/borrow.py::act` (only checks login).
2. It calls `BorrowService.perform(7, user_id, "approve")`.
3. The service loads the request, works out the user's **role** (owner/borrower/neither), and asks
   `BorrowStateMachine.next_status(PENDING, APPROVE, OWNER)` → `APPROVED` (or raises an error).
4. Business checks: start date not passed, no overlapping booking.
5. Inside one DB transaction: optimistic status update, publish `BorrowEvent("approve")`,
   auto-decline clashing pending requests (each publishes its own event).
6. `NotificationListener` hears the events and writes notifications to the borrower(s).
7. Route flashes "Request approved" and redirects. Any `DomainError` becomes a friendly flash message.

## 3. Design patterns

### Used

#### State (Behavioral), `app/state_machine.py`
- **Why:** a borrow request has 6 statuses and rules about who can move it where. That is the
  core business logic of the app.
- **Problem solved:** without it, every route would carry `if status == ... and user == ...` checks,
  and they would drift apart. One wrong check means a borrower approving their own request.
- **How:** a single transition table maps `(current status, action) → (next status, allowed roles)`.
  `next_status()` validates a move; `available_actions()` tells the UI which buttons to show, so the
  UI and the rules can never disagree.
- **Simpler alternative considered:** a class per state (classic GoF State) is heavier: 6 classes
  that mostly differ by one line. A table is the same idea with less code. If states later gain
  real behaviour (e.g. DISPUTED triggers an admin workflow) we can promote rows to classes.

#### Observer (Behavioral), `app/events.py`, `app/listeners.py`
- **Why:** every lifecycle step must notify someone, and we expect more reactions later (email,
  SMS, karma points).
- **Problem solved:** `BorrowService` would otherwise call notification code directly and grow with
  each new side effect. That breaks Single Responsibility and Open/Closed.
- **How:** `BorrowService` publishes `BorrowEvent(name, request, actor)` on an `EventBus`.
  `NotificationListener` subscribes and decides *who* gets *what* message. Adding email =
  write `EmailListener`, add one `subscribe` line.
- **Note:** the bus is synchronous and runs inside the same DB transaction, so a failed notification
  rolls back the status change: no "approved but nobody told" state.

#### Factory (Creational), application factory `create_app()` in `app/__init__.py`
- **Why:** tests need many independent app instances, each with its own temporary database and
  settings (e.g. CSRF off).
- **Problem solved:** a module-level global `app` would share one DB across tests and make config
  changes hard.
- **How:** `create_app(overrides)` builds and configures a fresh Flask app every call.
  (`ServiceContainer` plays a similar role for the business layer: it builds all services for one
  connection, so routes never construct their own dependencies.)

#### Repository (architectural pattern, not GoF), `app/repositories.py`
- **Why:** keeps SQL out of business logic. Services read like the rules they implement.
- **Benefit:** moving to PostgreSQL or an ORM touches one file; services are tested against a real
  (temporary) SQLite or PostgreSQL DB without mocking SQL strings.

#### Adapter (Structural), `Database` in `app/db.py`
- **Why:** production runs on PostgreSQL, but anyone cloning the project should be able to run it
  and its tests with zero setup (SQLite).
- **Problem solved:** the two drivers differ (`%s` vs `?` placeholders, row types, how transactions
  begin and commit). Without an adapter, every repository would need `if postgres:` branches.
- **How:** `Database` exposes one small interface (`one`, `all`, `scalar`, `execute`,
  `transaction()`, `init_schema()`) and translates to whichever driver `DATABASE_URL` selects.
  Repositories use only SQL both databases understand (`RETURNING id`, `CASE WHEN EXISTS`,
  `LOWER(x) LIKE`, ISO-text dates).
- **Proof it works:** the same 77 tests pass on both (`TEST_DATABASE_URL` switches the suite to PostgreSQL).
- **Why not an ORM (SQLAlchemy)?** It would also work, but adds a large dependency and hides the SQL
  that the business rules (overlap checks, optimistic locking) depend on. For ~25 queries, an
  80-line adapter is easier to read and explain.

### Deliberately not used

| Pattern | Why not |
|---|---|
| **Singleton** (DB connection) | One connection per HTTP request via `flask.g` is safer with threads and lets each test have its own DB. A singleton would be global mutable state. |
| **Strategy** (search ranking / pricing) | Only one search behaviour and no pricing. Adding an interface for one implementation is speculative. It becomes worth it if we add e.g. "sort by distance" vs "sort by rating". |
| **Builder** | Objects are small dicts with ~5 fields; constructors/dicts are clearer. |
| **Decorator (GoF)** | Not needed. (We do use Python's `@login_required` function decorator, a related but simpler idea.) |
| **Command** | Actions are already data (`"approve"`) fed into the state machine; undo/queueing isn't a requirement. |
| **Facade** | Services already give routes a simple interface; another layer would be ceremony. |

## 4. Implementation highlights (edge cases handled)

- **Dates:** past start, end before start, longer than the owner's max, more than 90 days ahead,
  invalid strings. Same-day loans are allowed.
- **Double booking:** inclusive range overlap check on request *and* again on approval; adjacent
  ranges are allowed; approving auto-declines clashing pending requests.
- **Overdue items** stay blocked until actually returned (a `BORROWED` loan's effective end is
  `max(end_date, today)`), so nobody can book an item that hasn't come back.
- **Stale approvals:** owner can't approve a request whose start date has already passed.
- **Race conditions:** status updates are optimistic (`UPDATE ... WHERE status = <expected>`); if two
  clicks race, the second gets "this request was just updated, refresh".
- **Permissions:** own-item borrowing blocked; strangers can't act on a request; only owners edit or
  unlist; can't unlist an item with an active/approved loan.
- **Duplicates:** one pending request per borrower per item; one review per party per loan
  (DB `UNIQUE` constraint as backstop).
- **Security:** CSRF tokens (constant-time compare), mandatory 32+ char secret key in production, HTTPS-only `HttpOnly` `SameSite=Lax` session cookie, security headers, hashed passwords, identical error for unknown
  email and wrong password, open-redirect-safe `next`, parameterised SQL, Jinja auto-escaping.

### Performance

With a hosted database every query is a network round trip, and opening a new encrypted
connection costs 100-300 ms, so the app is designed around **few round trips per page**:

| Technique | Where | Effect |
|---|---|---|
| Connection pool (psycopg_pool), reused across requests | `app/db.py` | No new TLS handshake per page; idle connections are pinged only after 30 s and replaced if the server dropped them |
| Lazy database access | `services()` in `app/routes/__init__.py` | Static files and `/healthz` never touch the database |
| User + badge counts in one query | `UserRepository.get_with_counts` | Every page used to spend 3 queries on this; now 1 |
| User + trust stats in one query | `UserRepository.get_with_stats` | Item page 8 → 4 queries, profile 6 → 3 |
| Indexes on review lookups | `schema_*.sql` | Owner ratings on every item card stay fast as data grows |
| Versioned, year-long static caching | `asset_version` in `base.html` | Repeat visits don't download the stylesheet at all |
| Non-blocking web font | `base.html` | Pages paint immediately in the system font |
| gthread workers (2 x 4 threads) | `gunicorn.conf.py` | Several visitors served at once on one small instance |
| Photos shrunk in the browser before upload | `items/form.html` | A 5 MB phone photo uploads as ~300 KB |
| Busy state on submit buttons | `base.html` | Instant feedback and no double submissions |

Measured with 30 ms simulated latency per query and 150 ms per new connection, the seven
main pages went from **1,649 ms to 615 ms** in total. Every response carries a
`Server-Timing` header (visible in browser dev tools) with total time and query count,
requests slower than 500 ms are logged, and `test_performance.py` fails if a page exceeds its
query budget.

## 5. How SOLID shows up

| Principle | Where |
|---|---|
| **S**ingle Responsibility | Routes handle HTTP only; services handle rules; repositories handle SQL; `NotificationListener` only writes notifications; `validation.py` only validates. |
| **O**pen/Closed | New side effect → new listener, no change to `BorrowService`. New status/action → new rows in the transition table. |
| **L**iskov Substitution | Any object with `handle(event)` can be subscribed (`EventListener` Protocol); any callable returning a `date` works as the clock (tests use `FixedClock`). |
| **I**nterface Segregation | Small focused repositories (`ItemRepository`, `ReviewRepository`, ...) instead of one giant DAO; each service gets only what it needs. |
| **D**ependency Inversion | Services receive their repositories, event bus and clock through the constructor (`ServiceContainer` wires them), so tests inject a temp DB and a fixed date. |

## 6. Testing

`python -m pytest -q` → **108 tests** (unit + integration), ~40 s, on SQLite or PostgreSQL.

| File | Covers |
|---|---|
| `test_state_machine.py` | Every legal transition, illegal transitions, wrong-role denials, button lists, final states |
| `test_borrow_service.py` | Request validation (dates, own item, duplicates, overlaps, unlisted), full lifecycle, auto-decline, stale approval, overdue blocking, optimistic locking, notifications |
| `test_other_services.py` | Registration/login validation, hashing, item validation & ownership, search filters, unlisting rules, review rules and trust stats |
| `test_security.py` | Production refuses a missing/weak secret key, secure cookie flags, security headers, seed guard |
| `test_photos.py` | Resizing, JPEG conversion, GPS/EXIF stripping, rejecting non-images, replacing/removing photos, serving over HTTP |
| `test_performance.py` | Query budget per page, static files and health check never open a DB connection, versioned CSS, badge counts, Server-Timing header |
| `test_web.py` | Integration through HTTP: public browse, login redirects, full two-user borrow flow with notification badge and review, friendly errors instead of 500s, 404s, CSRF rejection |

**Key scenarios and expected results**

| Scenario | Expected |
|---|---|
| Request days 3-4 when days 1-3 are approved | "already booked" (overlap on day 3) |
| Request days 4-5 in the same case | Accepted (adjacent is fine) |
| Approve request A while B overlaps and is pending | A → APPROVED, B → REJECTED, B's borrower notified |
| Borrower clicks "approve" on own request | 403 "Only the owner can 'approve'..." |
| Return confirmed 3 days after end date | RETURNED, borrower's *late returns* = 1 |
| Item overdue, someone requests today | "already booked" until owner confirms return |
| Owner unlists an item that's out | "has an approved or active loan" |
| Form posted without CSRF token | 400 "session expired" |

## 7. Interview preparation

**Why this architecture?** Small domain, tight deadline, needs to be demo-able and explainable.
A layered monolith gives separation of concerns without the overhead of an API + SPA or services.
Server-rendered pages mean zero frontend build tooling and the UI works without JavaScript.

**What happens when a new feature arrives?**
- *Email/SMS reminders* → add `EmailListener` (Observer) and a daily job that queries overdue loans.
- *"Report damage / dispute" step* → add `DISPUTED` status + rows in the transition table; UI buttons
  appear automatically via `available_actions()`.
- *Admin-verified communities* → add `communities` table and `role` on users; restrict search by
  the viewer's community in `ItemRepository.search`.
- *Several photos per item* → `item_photos` link table instead of `items.photo_id`; `PhotoRepository` is unchanged.
- *JSON API / mobile app* → add API blueprints that call the same services; business logic untouched.

**Scaling path:** already on PostgreSQL → add a connection pool (psycopg_pool) → move photos to object
storage (S3/R2) with a CDN once they outgrow the database → run several app instances
behind a load balancer (sessions are already cookie-based/stateless) → move listeners to a
background queue (Celery/RQ) if notifications become slow → add full-text search when the
catalogue grows.

**Weaknesses / trade-offs (say these before the interviewer does):**
- Overlap check + insert isn't fully serialised; two simultaneous requests could both pass the
  check. Low risk at community scale; fix with `BEGIN IMMEDIATE` or a Postgres exclusion constraint.
- Notifications are in-app only (no email), and marking them read happens on a GET.
- No image uploads, no admin/moderation, no email verification.
- `LIKE '%q%'` search doesn't scale to large catalogues.
- Server-rendered UI means full page reloads; fine here, less slick than an SPA.

**10 likely questions**

1. **Why Flask and PostgreSQL, and why keep SQLite?** PostgreSQL is a reliable, hosted-anywhere database
   for real users; SQLite keeps local setup at zero for reviewers and tests. The `Database` adapter and
   repository layer let both run the same code.
2. **How do you prevent double booking?** Inclusive range overlap query (`start ≤ otherEnd AND
   end ≥ otherStart`) against APPROVED/BORROWED loans, checked at request time and again at approval.
   Approving auto-declines clashing pending requests.
3. **Why does the owner confirm the return, not the borrower?** The owner is the one at risk; if
   the borrower could mark it returned, the trust signal would be meaningless.
4. **Where is the State pattern and why a table?** `state_machine.py`. All legal moves in one place;
   a table is less code than six state classes and is easy to read in an interview.
5. **What does the Observer give you here?** `BorrowService` doesn't know notifications exist. New
   reactions are new listeners, so the service stays closed for modification.
6. **How do you handle concurrency?** Optimistic locking on status updates (`WHERE status = expected`,
   check rowcount). Each use case runs in one transaction (`with conn:`), so partial updates roll back.
7. **How did you test date logic without flaky tests?** The clock is injected; tests use `FixedClock`
   and move "today" forward to simulate overdue loans.
8. **How do you handle errors?** Services raise typed `DomainError`s (validation, not found, permission,
   conflict). One Flask handler turns them into flash messages/status codes; no stack traces for users.
9. **What security measures did you add?** Password hashing, CSRF tokens, ownership checks in services
   (not just hidden buttons), parameterised SQL, auto-escaped templates, safe redirects.
10. **What would you build next?** Email reminders before due date, password reset, community
    verification by admins, and waitlists ("notify me when available").

## 8. Final design summary

| Design Pattern | Category | Implementation Location | Purpose |
|---|---|---|---|
| State (table-driven) | Behavioral | `app/state_machine.py` | Single source of truth for borrow-request status transitions and who may perform them |
| Observer | Behavioral | `app/events.py`, `app/listeners.py`, used in `BorrowService` | Decouple lifecycle changes from side effects like notifications |
| Factory (application factory) | Creational | `create_app()` in `app/__init__.py` (+ `ServiceContainer`) | Build isolated, configurable app/service instances, especially for tests |
| Repository | Architectural | `app/repositories.py` | Isolate all SQL from business logic |
| Adapter | Structural | `Database` in `app/db.py` | Run the same repositories on PostgreSQL and SQLite |

**Architecture:** layered Flask monolith (routes → services → repositories → Database adapter → PostgreSQL / SQLite), server-rendered UI.

**SOLID:** thin single-purpose layers (S), extend via listeners/transition rows (O), protocol-based
listeners and injectable clock (L, D), small focused repositories (I).

**Key engineering decisions:** owner-controlled lifecycle for trust; date-range booking instead of
a simple "available" flag; overdue loans block the item until returned; validation and permissions
enforced in services, not just the UI; injected clock for deterministic tests; optimistic locking
and one transaction per use case.
