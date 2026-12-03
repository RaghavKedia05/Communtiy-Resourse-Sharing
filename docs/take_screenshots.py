"""Regenerate the README screenshots from a running local demo.

    python seed.py --reset          # fresh demo data
    python run.py                   # in another terminal
    pip install playwright          # one-off; uses the Edge or Chrome you already have
    python docs/take_screenshots.py

Each demo user gets their own browser context (their own cookies), exactly like
separate people on separate phones.
"""

import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:5000"
PASSWORD = "password123"                      # the local demo password from seed.py
OUT = Path(__file__).parent / "screenshots"
DESKTOP = {"width": 1280, "height": 860}
PHONE = {"width": 390, "height": 844}


def browser_for(p):
    for channel in ("msedge", "chrome"):
        try:
            return p.chromium.launch(channel=channel)
        except Exception:                     # that browser isn't installed; try the next
            continue
    return p.chromium.launch()


def login(browser, email, viewport=DESKTOP):
    context = browser.new_context(viewport=viewport, color_scheme="light", device_scale_factor=1)
    page = context.new_page()
    page.goto(f"{BASE}/login")
    page.fill("input[name=email]", email)
    page.fill("input[name=password]", PASSWORD)
    page.click(".auth-form button[type=submit]")
    page.wait_for_load_state("networkidle")
    return page


def account_of(page) -> str:
    return re.search(r"acct=(\d+)", page.url).group(1)


def shot(page, name, full_page=False, selector=None):
    page.wait_for_load_state("networkidle")
    target = OUT / f"{name}.png"
    if selector:
        page.locator(selector).first.screenshot(path=target)
    else:
        page.screenshot(path=target, full_page=full_page)
    print("saved", target.name)


def item_id(page, title) -> str:
    page.goto(f"{BASE}/?q={title}&acct={account_of(page)}")
    return re.search(r"/items/(\d+)", page.locator(".item-card").first.get_attribute("href")).group(1)


def main():
    OUT.mkdir(exist_ok=True)
    with sync_playwright() as p:
        browser = browser_for(p)

        # 1. Home page for a visitor
        visitor = browser.new_context(viewport=DESKTOP, color_scheme="light").new_page()
        visitor.goto(BASE)
        shot(visitor, "01-browse", full_page=False)

        # 2. Item page: free-from date, price saved, owner's trust, request box (Meera viewing a tent)
        meera = login(browser, "meera@demo.test")
        acct = account_of(meera)
        tent = item_id(meera, "arduino")
        meera.goto(f"{BASE}/items/{tent}?acct={acct}")
        shot(meera, "02-item-detail")

        # 3. Owner's requests: pending request with borrower trust, approved loan waiting for the code
        aarav = login(browser, "aarav@demo.test")
        aarav.goto(f"{BASE}/requests?tab=incoming&acct={account_of(aarav)}")
        shot(aarav, "03-owner-requests", full_page=True)

        # 4. Borrower's side: the 4-digit handover code, "Need it longer?"
        rohan = login(browser, "rohan@demo.test")
        rohan.goto(f"{BASE}/requests?tab=outgoing&acct={account_of(rohan)}")
        shot(rohan, "04-borrower-code", selector=".request:has(.handover-code)")
        rohan.locator(".request:has(.extend-menu) summary").first.click()
        shot(rohan, "05-ask-for-more-time", selector=".request:has(.extend-menu[open])")

        # 5. Owner answers an extension request
        kabir = login(browser, "kabir@demo.test")
        kabir.goto(f"{BASE}/requests?tab=incoming&acct={account_of(kabir)}")
        shot(kabir, "06-extension-request", selector=".request:has(.extension)")

        # 6. Dashboard: what's out, what's borrowed, and the deadline calendar (Priya has an overdue tent)
        priya = login(browser, "priya@demo.test")
        priya.goto(f"{BASE}/dashboard?acct={account_of(priya)}")
        shot(priya, "07-dashboard", full_page=True)

        # 7. I need this board, and the asker's view of offers
        priya.goto(f"{BASE}/wants?acct={account_of(priya)}")
        shot(priya, "08-needs-board")
        priya.locator(".want-card", has_text="tripod").first.click()
        shot(priya, "09-need-offers")

        # 8. Trust profile
        priya.goto(f"{BASE}/users/{account_of(rohan)}?acct={account_of(priya)}")
        shot(priya, "10-trust-profile")

        # 9. Sharing an item: photo, price, custom loan length
        aarav.goto(f"{BASE}/items/new?acct={account_of(aarav)}")
        aarav.fill("input[name=title]", "Canon EOS 1500D camera")
        aarav.fill("input[name=estimated_price]", "32000")
        aarav.fill("input[name=max_days]", "10")
        shot(aarav, "11-share-item", selector="form.card")

        # 10. Two accounts in one browser, one per tab
        both = browser.new_context(viewport=DESKTOP, color_scheme="light")
        tab1 = both.new_page()
        for email in ("aarav@demo.test", "priya@demo.test"):
            tab1.goto(f"{BASE}/login")
            tab1.fill("input[name=email]", email)
            tab1.fill("input[name=password]", PASSWORD)
            tab1.click(".auth-form button[type=submit]")
            tab1.wait_for_load_state("networkidle")
        tab1.locator("details.menu summary").click()
        tab1.screenshot(path=OUT / "12-switch-account.png",
                        clip={"x": 560, "y": 0, "width": 720, "height": 430})
        print("saved 12-switch-account.png")
        tab1.locator("details.menu summary").click()

        # 11. Phone view
        phone = login(browser, "priya@demo.test", viewport=PHONE)
        phone.goto(f"{BASE}/dashboard?acct={account_of(phone)}")
        shot(phone, "13-phone-dashboard")

        browser.close()


if __name__ == "__main__":
    main()
