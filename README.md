# ShareCircle: Community Resource Sharing

A web app where people in a college hostel or residential community lend and borrow
occasional-use items (calculators, tools, books, sports gear) from each other.

**Stack:** Python 3.10+ · Flask (backend + server-rendered Jinja frontend) · SQLite (persistent storage) · pytest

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

Demo accounts (created by `seed.py`, password `password123`):

| Email | Who | What to try |
|---|---|---|
| `aarav@demo.test` | Aarav, Hostel A | Has a **pending** request to approve and an **approved** drill to hand over |
| `priya@demo.test` | Priya, Hostel A | Has an **overdue** tent; has reviews from a completed loan |
| `rohan@demo.test` | Rohan, Hostel B | Lender of the overdue tent; borrower waiting for the drill |

Run the tests:

```powershell
python -m pytest -q
```

Configuration (environment variables): `SECRET_KEY` (**required in production**, 32+ random
characters), `DATABASE` (path to the SQLite file, default `instance/community_share.db`),
`PORT` (local only, default 5000), `FLASK_DEBUG=1` (local only).

## Deploy

The production entry point is **`wsgi.py`** (`application` object). In production the app:

- **refuses to start** unless `SECRET_KEY` is set to 32+ characters (a known key would let anyone forge logins);
- sends the session cookie **only over HTTPS**, never to JavaScript, and not on cross-site posts;
- adds `X-Content-Type-Options`, `X-Frame-Options` and `Referrer-Policy` headers.

Never run `seed.py` on a live site: it would replace real accounts with demo ones whose password is public.
It refuses to touch a database that already has accounts unless you pass `--reset`.

### PythonAnywhere (free, keeps the SQLite file)

1. In a PythonAnywhere **Bash console**:
   ```bash
   git clone https://github.com/RaghavKedia05/Communtiy-Resourse-Sharing.git
   cd Communtiy-Resourse-Sharing
   python3 -m venv .venv && source .venv/bin/activate
   pip install -r requirements.txt
   python -c "import secrets; print(secrets.token_hex(32))"     # copy this: it's your SECRET_KEY
   ```
2. **Web** tab → *Add a new web app* → *Manual configuration* → Python 3.10 or newer.
3. Set **Virtualenv** to `/home/<username>/Communtiy-Resourse-Sharing/.venv` and add a **static files**
   mapping: URL `/static/` → `/home/<username>/Communtiy-Resourse-Sharing/app/static`.
4. Replace the contents of the **WSGI configuration file** with:
   ```python
   import os, sys
   sys.path.insert(0, "/home/<username>/Communtiy-Resourse-Sharing")
   os.environ["SECRET_KEY"] = "<the key from step 1>"
   from wsgi import application
   ```
5. Turn on **Force HTTPS**, click **Reload**, and open `https://<username>.pythonanywhere.com`.

To update: `cd ~/Communtiy-Resourse-Sharing && git pull`, then **Reload** in the Web tab.

### Other hosts

Any host with a persistent disk works (Fly.io or Railway with a volume, a VPS). Install a WSGI server,
set `SECRET_KEY` and `DATABASE` (on the persistent volume), and run e.g. `gunicorn wsgi:application`.
Avoid hosts whose filesystem is wiped on restart (such as Render's free tier) unless you move to PostgreSQL.

## Features

- **Accounts:** register / log in with a community (hostel, block); passwords hashed.
- **List items:** title, description, category, condition, and the **longest loan the owner allows**.
  Owners can edit, unlist and relist.
- **Discover:** keyword search, category and community filters, "available now" toggle.
- **Borrow workflow:** request dates → owner approves/declines → owner marks *handed over* →
  owner confirms *returned*. Either side can cancel before hand-over.
- **No double booking:** overlapping dates are rejected; approving one request auto-declines
  clashing pending ones (with a notification explaining why).
- **Overdue tracking:** loans past their end date are flagged, and the item stays blocked until returned.
- **Trust:** two-way 1–5★ reviews after each completed loan; profiles show rating, times lent/borrowed
  and late returns.
- **Notifications:** in-app alerts for every step, with an unread badge.
- **Security basics:** CSRF tokens, HTTPS-only session cookies and security headers in production, mandatory secret key, parameterised SQL, open-redirect-safe login, ownership
  checks on every action.

## Project structure

```
community-share/
├── run.py                  # local development server
├── wsgi.py                 # production entry point (strict security settings)
├── seed.py                 # demo data (goes through the real services; guarded)
├── requirements.txt
├── app/
│   ├── __init__.py         # create_app() factory, CSRF, error handlers
│   ├── db.py               # SQLite connection per request
│   ├── schema.sql          # tables + indexes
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
└── tests/                  # 71 unit + integration tests
```

See [DESIGN.md](DESIGN.md) for the architecture, design patterns, and trade-offs.

## Assumptions

- Hand-over and return happen in person; the app coordinates, it doesn't handle payments or deposits.
- The **owner** confirms both hand-over and return, since they're the one who needs proof the item came back.
- Anyone can register; a community is a free-text label (no admin verification in this version).
- Dates are whole days, inclusive; bookings up to 90 days ahead; loans up to 30 days (owner can set lower).
