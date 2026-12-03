# ShareCircle: borrow from your neighbours

**ShareCircle lets people in a hostel, college or apartment block lend and borrow things they
only need now and then:** a calculator for an exam, a drill for an afternoon, a tent for a weekend.

Instead of everyone buying their own, one person lists the item, a neighbour asks for some dates,
they meet to hand it over, and the app keeps track of who has what and when it's due back.

![Home page](docs/screenshots/01-browse.png)

---

## How it works, in 6 steps

### 1. Find something and pick your dates
Search or tap a category. Every card says **Available now** or **Free from 7 Dec**. If an item is
lent out, you can still **book it in advance**: the date picker starts on the first free day, and
dates that are already taken can't be booked twice.

![Item page](docs/screenshots/02-item-detail.png)

### 2. The owner approves, seeing your track record
The owner sees your request with your **trust profile**: rating, on-time returns and late returns.
They approve or decline in one tap. Clashing requests for the same dates are declined automatically.

![Owner's requests](docs/screenshots/03-owner-requests.png)

### 3. Meet up and confirm with a 4-digit code
After approval the borrower gets a **handover code**. The owner types it in to mark the item handed
over, so it can't be marked without the borrower actually being there.

![Handover code](docs/screenshots/04-borrower-code.png)

### 4. Need it longer? Done early?
The borrower can **ask for more days** (the owner approves or declines) or tap
**"I returned it early"**. The owner confirms the return, and the freed-up days open for others.

| Ask for more time | Owner decides |
|---|---|
| ![Ask for more time](docs/screenshots/05-ask-for-more-time.png) | ![Extension request](docs/screenshots/06-extension-request.png) |

### 5. See everything at a glance
**Dashboard** shows what you've lent and borrowed right now, what's overdue, how much you've saved,
and a **calendar of pickup and return dates**.

![Dashboard with calendar](docs/screenshots/07-dashboard.png)

### 6. Rate each other
After the return, both people leave a 1-5 star review. Profiles show an on-time-return percentage,
so good borrowers are easy to spot.

![Trust profile](docs/screenshots/10-trust-profile.png)

---

## More features

| Feature | What it does |
|---|---|
| **"I need this" board** | Can't find it? Post what you need. Neighbours who own one offer it, and can link their listing. |
| **Impact counter** | "₹11,700 saved by borrowing", based on each item's estimated price. Shown on the home page, profiles and the Dashboard. |
| **Custom loan length** | Owners type any length from 1 to 180 days, or tap a quick pick (1 week, 1 month, semester). |
| **Two accounts, two tabs** | Log in to a second account from the menu. Each tab remembers which account it uses. |
| **Photos** | Shrunk on your phone before upload, location data removed. |
| **Notifications** | A bell badge for every step: request, approval, code, extension, return. |
| **Light / dark mode** | One tap on the moon / sun button. Remembered on your device; follows your phone's setting until you choose. |
| **Works on phones** | Responsive layout that fits small screens. |

| "I need this" board | Offers on your post |
|---|---|
| ![Needs board](docs/screenshots/08-needs-board.png) | ![Offers](docs/screenshots/09-need-offers.png) |

| Sharing an item | Switching accounts | On a phone |
|---|---|---|
| ![Share an item](docs/screenshots/11-share-item.png) | ![Switch account](docs/screenshots/12-switch-account.png) | ![Phone](docs/screenshots/13-phone-dashboard.png) |

---

## How it's built (in one minute)

```
Browser ──► Flask routes ──► Services (the rules) ──► Repositories (SQL) ──► PostgreSQL / SQLite
              (HTTP only)      borrow, items, wants,     one class per table
                               reviews, auth
```

- **Python + Flask** renders the pages on the server; there is very little JavaScript.
- **PostgreSQL** in production, **SQLite** for zero-setup local runs, same code for both.
- **A state machine** (`app/state_machine.py`) lists every legal step of a loan
  (requested → approved → handed over → returned, plus cancel, decline, extend, report return)
  and who may take it. Nothing else decides that.
- **Events** (`app/events.py`): the borrow service announces "approved"; a listener turns it into a
  notification. Adding email later means adding a listener, not changing the borrowing code.
- **108 automated tests** cover the rules, the web pages, security and speed (queries per page).

See [DESIGN.md](DESIGN.md) for the full architecture and design patterns.

---

## Run it on your computer

```powershell
cd community-share
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python seed.py                  # demo users, items and loans
python run.py                   # open http://localhost:5000
```

Log in as any demo user with the password `password123` (local demo only):

| Email | Try this |
|---|---|
| `aarav@demo.test` | Approve Priya's request; enter Rohan's code to hand over the drill |
| `rohan@demo.test` | See your handover code; ask for more time |
| `kabir@demo.test` | Approve or decline Rohan's extension request |
| `priya@demo.test` | An overdue tent, a reported early return, offers on your tripod post |
| `meera@demo.test` | Book the Arduino kit in advance |

Run the tests:

```powershell
python -m pytest -q
```

Regenerate the screenshots (with the demo running): `pip install playwright`, then
`python docs/take_screenshots.py`.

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

## Project structure

```
community-share/
├── run.py / wsgi.py        # local server / production entry point
├── gunicorn.conf.py        # production server settings
├── seed.py                 # demo data (refuses to touch real accounts)
├── app/
│   ├── routes/             # pages: items, borrow (requests, loans), wants, users, auth
│   ├── services/           # the rules: borrowing, items, needs board, reviews, sign-up
│   ├── repositories.py     # all SQL
│   ├── state_machine.py    # every legal step of a loan
│   ├── accounts.py         # one account per browser tab
│   ├── availability.py     # "Free from 8 Dec"
│   ├── calendar_view.py    # the deadline calendar
│   ├── templates/, static/ # HTML and CSS
│   └── schema_*.sql        # tables (upgraded automatically on start)
├── docs/screenshots/       # images used in this README
└── tests/                  # 108 tests
```

## Assumptions

- Hand-over and return happen in person; the app coordinates, it doesn't take payments or deposits.
- The **owner** confirms the return, because they're the one who needs proof it came back.
- Anyone can register; a community is a free-text label (no admin verification yet).
- Dates are whole days, inclusive; bookings up to 90 days ahead; loans up to 180 days.
