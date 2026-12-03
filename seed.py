"""Load demo data into an empty database:  python seed.py
Wipe an existing database and reload the demo:  python seed.py --reset

Local runs use the documented demo password (password123). For a database on the
internet (any DATABASE_URL), you must choose a private one, because the default is
public in the README:

    $env:DATABASE_URL  = "postgresql://..."      # your live database
    $env:SEED_PASSWORD = "a-long-private-password"
    python seed.py

Everything goes through the real services, so the demo data obeys the same
rules as the app. Shifted clocks are used to create loans "in the past" so
completed, overdue and active loans can be demonstrated.
"""

import os
import sys
from datetime import date, timedelta
from urllib.parse import urlsplit

from app import create_app, db
from app.services import ServiceContainer

LOCAL_DEMO_PASSWORD = "password123"

USERS = [
    ("Aarav Mehta", "aarav@demo.test", "Hostel A"),
    ("Priya Nair", "priya@demo.test", "Hostel A"),
    ("Rohan Das", "rohan@demo.test", "Hostel B"),
    ("Meera Iyer", "meera@demo.test", "Hostel B"),
    ("Kabir Singh", "kabir@demo.test", "Hostel C"),
]

# Rough shop price in rupees, for the "saved by borrowing" impact counter.
PRICES = {'Casio fx-991EX scientific calculator': 1500, 'Bosch cordless drill + bit set': 6500, 'Introduction to Algorithms (CLRS), 3rd ed.': 1100, 'Yonex badminton racket pair + shuttles': 2400, 'USB-C to HDMI adapter': 900, 'Electric kettle 1.5L': 1200, 'Camping tent (3 person)': 4500, 'Engineering drawing kit': 800, 'Digital multimeter': 1300, 'Yoga mat + blocks': 1600, 'Organic Chemistry by Clayden': 2200, 'Steam iron': 1400, 'Arduino Uno starter kit': 2800, 'Football (size 5)': 900, 'Hammer + screwdriver set': 700}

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
        ("Digital multimeter", "Electronics", "Good", 5, "Good for circuits lab. Leads included."),
    ],
    "meera@demo.test": [
        ("Yoga mat + blocks", "Sports & Outdoors", "Like new", 7, "6 mm mat, two foam blocks."),
        ("Organic Chemistry by Clayden", "Books & Notes", "Good", 21, "2nd edition, no markings."),
        ("Steam iron", "Kitchen & Home", "Good", 2, "Please empty the water tank after use."),
    ],
    "kabir@demo.test": [
        ("Arduino Uno starter kit", "Electronics", "Good", 10, "Board, breadboard, sensors and jumper wires."),
        ("Football (size 5)", "Sports & Outdoors", "Fair", 3, "Pumped and ready."),
        ("Hammer + screwdriver set", "Tools & DIY", "Good", 4, "Basic toolkit for small repairs."),
    ],
}


def describe(url: str) -> str:
    """Database location for messages, with any password hidden."""
    if db.is_postgres_url(url):
        parts = urlsplit(url)
        return f"PostgreSQL database '{parts.path.lstrip('/')}' on {parts.hostname}"
    return url


def choose_password(url: str) -> str | None:
    password = os.environ.get("SEED_PASSWORD", "")
    if password:
        return password if len(password) >= 8 else None
    # The default password is printed in the README, so only allow it for local files.
    return None if db.is_postgres_url(url) else LOCAL_DEMO_PASSWORD


def main(argv: list[str]) -> int:
    # Check the password before connecting, so a mistake never touches the database.
    password = choose_password(os.environ.get("DATABASE_URL", ""))
    if password is None:
        print("Set SEED_PASSWORD to a private password of at least 8 characters before seeding\n"
              "a database on the internet. The default demo password is public in the README,\n"
              "so anyone could log in to the demo accounts on a live site.", file=sys.stderr)
        return 1

    # Only used to resolve the database setting; no sessions are created here.
    app = create_app({"DEV_MODE": True, "SECRET_KEY": "seed-script-does-not-serve-requests"})
    url = app.config["DATABASE"]
    conn = db.Database.connect(url)          # create_app() already created the tables
    if conn.scalar("SELECT COUNT(*) AS n FROM users") and "--reset" not in argv:
        conn.close()
        print(f"Refusing to seed: {describe(url)} already contains accounts.\n"
              "Seeding only runs on an empty database, so real accounts are never touched.\n"
              "--reset DELETES all users, items and loans first. Use it only on a local demo:\n"
              "    python seed.py --reset", file=sys.stderr)
        return 1
    conn.drop_all()
    conn.init_schema()
    today = date.today()
    svc = ServiceContainer(conn)

    ids = {email: svc.auth.register(name, email, password, community)
           for name, email, community in USERS}
    item_ids = {}
    for email, items in ITEMS.items():
        for title, category, condition, max_days, desc in items:
            item_ids[title] = svc.items.create(ids[email], {
                "title": title, "category": category, "condition": condition,
                "max_days": max_days, "description": desc, "estimated_price": str(PRICES.get(title, ""))})

    aarav, priya, rohan = ids["aarav@demo.test"], ids["priya@demo.test"], ids["rohan@demo.test"]
    meera, kabir = ids["meera@demo.test"], ids["kabir@demo.test"]

    def code_of(service, request_id):
        """The handover code the borrower would show at pickup."""
        return {"code": service.borrow.requests.get(request_id)["handover_code"]}

    def dates(start_offset, length):
        start = today + timedelta(days=start_offset)
        return {"start_date": start.isoformat(),
                "end_date": (start + timedelta(days=length - 1)).isoformat()}

    def as_of(days_ago):
        return ServiceContainer(conn, clock=lambda: today - timedelta(days=days_ago))

    past = as_of(8)

    # 1. Pending: Priya wants Aarav's calculator (Aarav sees it under "Lending").
    svc.borrow.request_item(priya, item_ids["Casio fx-991EX scientific calculator"],
                            {**dates(1, 3), "message": "For my maths mid-sem on Thursday!"})

    # 2. Completed loan with reviews: Rohan borrowed Priya's adapter last week.
    r = past.borrow.request_item(rohan, item_ids["USB-C to HDMI adapter"],
                                 {**dates(-8, 3), "message": "Presentation day"})
    for action in ("approve", "handover"):
        past.borrow.perform(r, priya, action, code_of(past, r))
    as_of(6).borrow.perform(r, priya, "return")
    svc.reviews.add_review(r, priya, {"rating": 5, "comment": "Returned on time, great borrower."})
    svc.reviews.add_review(r, rohan, {"rating": 5, "comment": "Super helpful, thanks Priya!"})

    # 3. Overdue: Priya borrowed Rohan's tent and it was due four days ago.
    r = past.borrow.request_item(priya, item_ids["Camping tent (3 person)"],
                                 {**dates(-8, 5), "message": "Weekend trek"})
    for action in ("approve", "handover"):
        past.borrow.perform(r, rohan, action, code_of(past, r))

    # 4. Approved, awaiting hand-over: Rohan will collect Aarav's drill tomorrow.
    r = svc.borrow.request_item(rohan, item_ids["Bosch cordless drill + bit set"],
                                {**dates(1, 2), "message": "Putting up shelves"})
    svc.borrow.perform(r, aarav, "approve")

    # 5. Completed loan with reviews: Meera borrowed Aarav's algorithms book.
    r = past.borrow.request_item(meera, item_ids["Introduction to Algorithms (CLRS), 3rd ed."],
                                 {**dates(-8, 5), "message": "Revising for DSA finals"})
    for action in ("approve", "handover"):
        past.borrow.perform(r, aarav, action, code_of(past, r))
    as_of(4).borrow.perform(r, aarav, "return")
    svc.reviews.add_review(r, aarav, {"rating": 5, "comment": "Book came back in perfect shape."})
    svc.reviews.add_review(r, meera, {"rating": 4, "comment": "Very helpful and quick to reply."})

    # 6. Currently borrowed, not yet due: Rohan has Kabir's Arduino kit.
    r = as_of(2).borrow.request_item(rohan, item_ids["Arduino Uno starter kit"],
                                     {**dates(-2, 6), "message": "For my IoT mini project"})
    for action in ("approve", "handover"):
        as_of(2).borrow.perform(r, kabir, action, code_of(as_of(2), r))

    # 7. Pending: Kabir wants Meera's yoga mat this weekend.
    svc.borrow.request_item(kabir, item_ids["Yoga mat + blocks"],
                            {**dates(2, 2), "message": "Trying out a class"})

    # 8. Rohan asks Kabir for two more days with the Arduino kit (Kabir decides).
    svc.borrow.perform(r, rohan, "request_extension",
                       {"new_end_date": (today + timedelta(days=5)).isoformat(),
                        "note": "Demo got moved to Friday"})

    # 9. Meera has Priya's racket and says she gave it back early; Priya confirms.
    r = as_of(1).borrow.request_item(meera, item_ids["Yonex badminton racket pair + shuttles"],
                                     {**dates(-1, 2), "message": "Friendly match"})
    for action in ("approve", "handover"):
        as_of(1).borrow.perform(r, priya, action, code_of(as_of(1), r))
    svc.borrow.perform(r, meera, "report_return")

    # "I need this" board: needs nobody has listed yet, one with offers.
    tripod = svc.wants.post(priya, {"title": "Camera tripod for a weekend shoot", "category": "Electronics",
                                    "needed_by": (today + timedelta(days=4)).isoformat(),
                                    "details": "Any sturdy tripod, for 2 days."})
    svc.wants.offer(tripod, kabir, {"message": "I have a Digitek tripod, happy to lend it."})
    svc.wants.post(aarav, {"title": "Graphing calculator (TI-84 or similar)", "category": "Calculators & Stationery",
                           "details": "Need it for one exam next week."})
    sleeping_bag = svc.wants.post(kabir, {"title": "Sleeping bag", "category": "Sports & Outdoors",
                                          "details": "Going on a trek with Rohan's tent!"})
    svc.wants.offer(sleeping_bag, rohan, {"item_id": str(item_ids["Camping tent (3 person)"]),
                                          "message": "No sleeping bag, but the tent comes with mats."})

    conn.close()
    shown = password if password == LOCAL_DEMO_PASSWORD else "the SEED_PASSWORD you chose"
    print(f"Seeded {describe(url)}: {len(USERS)} users, {len(item_ids)} items, 7 loans.")
    print(f"Demo logins (password: {shown}):")
    for name, email, community in USERS:
        print(f"  {email:<18} {name} ({community})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
