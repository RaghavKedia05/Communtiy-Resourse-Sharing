"""Load demo data into an empty database:  python seed.py
Wipe an existing database and reload the demo:  python seed.py --reset

Everything goes through the real services, so the demo data obeys the same
rules as the app. A shifted clock is used to create one loan "in the past"
so the overdue state can be demonstrated.
"""

import sys
from datetime import date, timedelta
from urllib.parse import urlsplit

from app import create_app, db
from app.services import ServiceContainer

DEMO_PASSWORD = "password123"

USERS = [
    ("Aarav Mehta", "aarav@demo.test", "Hostel A"),
    ("Priya Nair", "priya@demo.test", "Hostel A"),
    ("Rohan Das", "rohan@demo.test", "Hostel B"),
]

ITEMS = {
    "aarav@demo.test": [
        ("Casio fx-991EX scientific calculator", "Calculators & Stationery", "Like new", 5,
         "Allowed in most exams. Comes with cover."),
        ("Bosch cordless drill + bit set", "Tools & DIY", "Good", 3,
         "Battery lasts ~1 hour. Please return charged."),
        ("Introduction to Algorithms (CLRS), 3rd ed.", "Books & Notes", "Good", 14,
         "Some highlighting in chapters 1-4."),
    ],
    "priya@demo.test": [
        ("Yonex badminton racket pair + shuttles", "Sports & Outdoors", "Good", 2, "Two rackets, 6 shuttles."),
        ("USB-C to HDMI adapter", "Electronics", "Like new", 7, "Works with MacBooks and most laptops."),
        ("Electric kettle 1.5L", "Kitchen & Home", "Fair", 4, ""),
    ],
    "rohan@demo.test": [
        ("Camping tent (3 person)", "Sports & Outdoors", "Good", 5, "Includes pegs and rain cover."),
        ("Engineering drawing kit", "Calculators & Stationery", "New", 10, "Drafter, compass and set squares."),
    ],
}


def describe(url: str) -> str:
    """Database location for messages, with any password hidden."""
    if db.is_postgres_url(url):
        parts = urlsplit(url)
        return f"PostgreSQL database '{parts.path.lstrip('/')}' on {parts.hostname}"
    return url


def main(argv: list[str]) -> int:
    # Only used to resolve the database setting; no sessions are created here.
    app = create_app({"DEV_MODE": True, "SECRET_KEY": "seed-script-does-not-serve-requests"})
    url = app.config["DATABASE"]
    conn = db.Database.connect(url)          # create_app() already created the tables

    if conn.scalar("SELECT COUNT(*) AS n FROM users") and "--reset" not in argv:
        conn.close()
        print(f"Refusing to seed: {describe(url)} already contains accounts.\n"
              "Seeding DELETES all existing users, items and loans and adds demo accounts with a\n"
              "public password. Never do this on a live site. For a local demo, run:\n"
              "    python seed.py --reset", file=sys.stderr)
        return 1
    conn.drop_all()
    conn.init_schema()
    today = date.today()
    svc = ServiceContainer(conn)

    ids = {email: svc.auth.register(name, email, DEMO_PASSWORD, community)
           for name, email, community in USERS}
    item_ids = {}
    for email, items in ITEMS.items():
        for title, category, condition, max_days, desc in items:
            item_ids[title] = svc.items.create(ids[email], {
                "title": title, "category": category, "condition": condition,
                "max_days": max_days, "description": desc})

    aarav, priya, rohan = ids["aarav@demo.test"], ids["priya@demo.test"], ids["rohan@demo.test"]
    calc = item_ids["Casio fx-991EX scientific calculator"]
    drill = item_ids["Bosch cordless drill + bit set"]
    tent = item_ids["Camping tent (3 person)"]
    adapter = item_ids["USB-C to HDMI adapter"]

    def dates(start_offset, length):
        start = today + timedelta(days=start_offset)
        return {"start_date": start.isoformat(),
                "end_date": (start + timedelta(days=length - 1)).isoformat()}

    # 1. Pending: Priya wants Aarav's calculator (Aarav sees it in "For my items").
    svc.borrow.request_item(priya, calc, {**dates(1, 3), "message": "For my maths mid-sem on Thursday!"})

    # 2. Completed loan with reviews: Rohan borrowed Priya's adapter last week.
    past = ServiceContainer(conn, clock=lambda: today - timedelta(days=8))
    r = past.borrow.request_item(rohan, adapter, {**dates(-8, 3), "message": "Presentation day"})
    for action in ("approve", "handover"):
        past.borrow.perform(r, priya, action)
    ServiceContainer(conn, clock=lambda: today - timedelta(days=6)).borrow.perform(r, priya, "return")
    svc.reviews.add_review(r, priya, {"rating": 5, "comment": "Returned on time, great borrower."})
    svc.reviews.add_review(r, rohan, {"rating": 5, "comment": "Super helpful, thanks Priya!"})

    # 3. Overdue: Priya borrowed Rohan's tent and it was due four days ago.
    r = past.borrow.request_item(priya, tent, {**dates(-8, 5), "message": "Weekend trek"})
    for action in ("approve", "handover"):
        past.borrow.perform(r, rohan, action)

    # 4. Approved, awaiting hand-over: Rohan will collect Aarav's drill tomorrow.
    r = svc.borrow.request_item(rohan, drill, {**dates(1, 2), "message": "Putting up shelves"})
    svc.borrow.perform(r, aarav, "approve")

    conn.close()
    print(f"Seeded {describe(url)}")
    print(f"Demo logins (password: {DEMO_PASSWORD}):")
    for name, email, community in USERS:
        print(f"  {email:<18} {name} ({community})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
