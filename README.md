# ShareCircle: Community Resource Sharing

A web app where people in a college hostel or residential community lend and borrow
occasional-use items (calculators, tools, books, sports gear) from each other.

**Stack:** Python 3.10+ · Flask (backend + server-rendered Jinja frontend) · **PostgreSQL** in production
(SQLite fallback for zero-setup local runs) · Pillow (photo processing) · pytest

## Run it

```powershell
cd community-share
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python seed.py                  # optional: demo data (use --reset to wipe an existing DB first)
python run.py                   # open http://localhost:5000
```

`run.py` is for local development only: it works without a `SECRET_KEY` and over plain HTTP.
With no `DATABASE_URL` set it uses a local SQLite file, so no database server is needed.
To develop against PostgreSQL instead, set `DATABASE_URL` first:

```powershell
$env:DATABASE_URL = "postgresql://user:password@localhost:5432/sharecircle"
python run.py
```

Demo accounts (created by `seed.py`; locally the password is `password123`, on a live database it is the `SEED_PASSWORD` you choose, see below):

| Email | Who | What to try |
|---|---|---|
| `aarav@demo.test` | Aarav, Hostel A | Has a **pending** request to approve and an **approved** drill to hand over |
| `priya@demo.test` | Priya, Hostel A | Has an **overdue** tent; has reviews from a completed loan |
| `rohan@demo.test` | Rohan, Hostel B | Lender of the overdue tent; borrower waiting for the drill; has an Arduino kit on loan |
| `meera@demo.test` | Meera, Hostel B | Has a pending request for her yoga mat; reviews from a completed loan |
| `kabir@demo.test` | Kabir, Hostel C | Lending his Arduino kit; waiting on the yoga mat |

Run the tests:

```powershell
python -m pytest -q                       # on SQLite (no setup)
$env:TEST_DATABASE_URL = "postgresql://postgres@localhost:5432/sharecircle_test"
python -m pytest -q                       # the same 83 tests on PostgreSQL (wipes that database)
```

Configuration (environment variables):

| Variable | Purpose |
|---|---|
| `SECRET_KEY` | **Required in production.** 32+ random characters. |
| `DATABASE_URL` | PostgreSQL connection string (`postgresql://...`). Tables are created automatically on first start. |
| `DATABASE` | SQLite file path, used only when `DATABASE_URL` is not set (default `instance/community_share.db`). |
| `DB_POOL_SIZE` | Max database connections per worker (default 5). |
| `WEB_CONCURRENCY`, `GUNICORN_THREADS` | Gunicorn workers (default 2) and threads per worker (default 4). |
| `PORT`, `FLASK_DEBUG=1` | Local development only. |

## Deploy

The production entry point is **`wsgi.py`** (`application` object). In production the app:

- **refuses to start** unless `SECRET_KEY` is set to 32+ characters (a known key would let anyone forge logins);
- sends the session cookie **only over HTTPS**, never to JavaScript, and not on cross-site posts;
- adds `X-Content-Type-Options`, `X-Frame-Options` and `Referrer-Policy` headers.

Never run `seed.py` on a live site: it would replace real accounts with demo ones whose password is public.
It refuses to touch a database that already has accounts unless you pass `--reset`.

### Render (web service) + PostgreSQL

Item photos are stored in the database, so the app keeps nothing on disk and works on hosts
like Render whose disk is wiped on every deploy.

1. **Create a PostgreSQL database.** Either a free [Neon](https://neon.tech) project (copy its
   connection string), or *New → PostgreSQL* on Render (copy the **Internal Database URL**;
   Render's free database expires after 30 days).
2. **New → Web Service** on Render, connect this GitHub repository, and set:

   | Setting | Value |
   |---|---|
   | Root Directory | *(leave empty)* |
   | Build Command | `pip install -r requirements.txt` |
   | Start Command | `gunicorn wsgi:application` |
   | Instance type | Free is fine to start |

3. **Environment variables:**

   | Key | Value |
   |---|---|
   | `SECRET_KEY` | click **Generate** |
   | `DATABASE_URL` | the PostgreSQL connection string from step 1 |

4. **Create Web Service.** When the deploy finishes, open the `https://<name>.onrender.com` URL.
   Tables are created automatically on first start. Every push to `main` redeploys.

### Keeping it fast

- **Put the web service and the database in the same region.** This matters more than anything
  else: every page makes a few database queries, and each one crosses the network. A web service in
  Oregon talking to a database in Singapore adds ~200 ms *per query*. On Render the region is shown
  on the service's page; on Neon it is under *Project settings*. If they differ, create the database
  again in the service's region (or the service in the database's).
- **Free instances sleep.** Render's free web services sleep after about 15 minutes without visitors,
  and the first visit after that takes up to a minute to wake. To avoid this, point a free uptime
  monitor (e.g. UptimeRobot or cron-job.org) at `https://<your-app>.onrender.com/healthz` every
  10 minutes. `/healthz` never touches the database, so it doesn't use up Neon's free compute hours
  (Neon's own database still sleeps after 5 idle minutes and takes about a second to wake).
  A paid instance stays awake.
- **Logging in is deliberately slower** (about half a second on a free instance): passwords are hashed
  with a slow algorithm so stolen hashes are hard to crack.
- To see where time goes, open the browser's dev tools → Network → a page → *Timing*: the
  `Server-Timing` entry shows server time and the number of database queries. Slow requests also
  appear in Render's logs as `Slow request: ...`.

### Optional: load demo data on the live site

Run this from your own computer, in the project folder. Use the **external** connection string
(Neon's connection string, or Render's *External Database URL*); the internal one only works inside Render.

```powershell
$env:DATABASE_URL  = "postgresql://..."            # your live database
$env:SEED_PASSWORD = "choose-a-private-password"   # 8+ characters; used for all demo accounts
python seed.py
Remove-Item Env:DATABASE_URL, Env:SEED_PASSWORD     # so later local runs use SQLite again
```

It only runs on an empty database (real accounts are never touched) and refuses to run without a
private password, because the local demo password is public in this README.

### Other hosts

Anything that runs Python works (Railway, Fly.io, a VPS, PythonAnywhere's paid plans): install the
requirements, set `SECRET_KEY` and `DATABASE_URL`, and run `gunicorn wsgi:application`.

## Features

- **Accounts:** register / log in with a community (hostel, block); passwords hashed.
- **List items with photos:** title, photo, description, category, condition, and the **longest loan the
  owner allows**. Photos are checked, resized and stripped of location data. Owners can edit, unlist and relist.
- **Discover:** keyword search, category and community filters, "available now" toggle.
- **Borrow workflow:** request dates → owner approves/declines → owner marks *handed over* →
  owner confirms *returned*. Either side can cancel before hand-over.
- **No double booking:** overlapping dates are rejected; approving one request auto-declines
  clashing pending ones (with a notification explaining why).
- **Overdue tracking:** loans past their end date are flagged, and the item stays blocked until returned.
- **Trust:** two-way 1–5★ reviews after each completed loan; profiles show rating, times lent/borrowed
  and late returns.
- **Notifications:** in-app alerts for every step, with an unread badge.
- **Clear next steps:** every loan shows a progress tracker and one sentence saying what to do next;
  the other person's email appears once a request is approved, so pickup is easy to arrange.
- **Responsive, light and dark:** works on phones and follows the device's dark mode.
- **Security basics:** CSRF tokens, HTTPS-only session cookies and security headers in production, mandatory secret key, parameterised SQL, open-redirect-safe login, ownership
  checks on every action.

## Project structure

```
community-share/
├── run.py                  # local development server
├── wsgi.py                 # production entry point (strict security settings)
├── gunicorn.conf.py        # production server settings (threads, port), read automatically
├── seed.py                 # demo data (goes through the real services; guarded)
├── requirements.txt
├── app/
│   ├── __init__.py         # create_app() factory, CSRF, error handlers
│   ├── db.py               # Database adapter: PostgreSQL (pooled) or SQLite
│   ├── schema_postgres.sql # tables + indexes (production)
│   ├── schema_sqlite.sql   # same tables for local runs and tests
│   ├── storage.py          # photo validation, resizing, metadata stripping
│   ├── formatting.py       # date / time display helpers for templates
│   ├── models.py           # enums & constants (statuses, categories)
│   ├── errors.py           # domain exceptions
│   ├── state_machine.py    # borrow-request lifecycle (State pattern)
│   ├── events.py           # EventBus (Observer pattern)
│   ├── listeners.py        # NotificationListener
│   ├── repositories.py     # all SQL (Repository pattern)
│   ├── services/           # business logic
│   │   ├── __init__.py     # ServiceContainer (wires everything)
│   │   ├── auth_service.py
│   │   ├── item_service.py
│   │   ├── borrow_service.py
│   │   ├── review_service.py
│   │   └── validation.py
│   ├── routes/             # thin HTTP controllers (Flask blueprints)
│   ├── templates/          # Jinja pages
│   └── static/style.css
└── tests/                  # 83 unit + integration tests (run on SQLite or PostgreSQL)
```

See [DESIGN.md](DESIGN.md) for the architecture, design patterns, and trade-offs.

## Assumptions

- Hand-over and return happen in person; the app coordinates, it doesn't handle payments or deposits.
- The **owner** confirms both hand-over and return, since they're the one who needs proof the item came back.
- Anyone can register; a community is a free-text label (no admin verification in this version).
- Dates are whole days, inclusive; bookings up to 90 days ahead; loans up to 30 days (owner can set lower).
