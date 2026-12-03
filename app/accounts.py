"""Several signed-in accounts in one browser, one per tab.

Browsers share cookies between all tabs of a site, so a cookie alone can't tell
two tabs apart. Instead the session cookie holds the list of accounts signed in
on this browser, and every link and form a page generates carries `?acct=<id>`
saying which of them that tab is using (the approach Gmail uses for multiple sign-ins).
A tab therefore keeps its account until the person switches it, even while
another tab uses a different one.

Safety rule: if a URL names an account that isn't signed in here (say it was
logged out in another tab), the request is treated as logged out. It never falls
back to a different account, so a form can't be submitted as the wrong person.
"""

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from flask import request, session

ACCOUNT_PARAM = "acct"
MAX_ACCOUNTS = 5


def signed_in_ids() -> list[int]:
    ids = session.get("accounts")
    if ids is None and "user_id" in session:        # cookie from before multi-account support
        ids = [session["user_id"]]
    return [int(i) for i in ids or []]


def _save(ids: list[int]) -> None:
    session.pop("user_id", None)
    session["accounts"] = ids


def add_account(user_id: int) -> None:
    """Sign an account in on this browser (the most recent one is the default)."""
    ids = [i for i in signed_in_ids() if i != user_id] + [user_id]
    _save(ids[-MAX_ACCOUNTS:])


def remove_account(user_id: int) -> None:
    _save([i for i in signed_in_ids() if i != user_id])


def account_for_request() -> int | None:
    """Which signed-in account this request (i.e. this tab) is acting as."""
    ids = signed_in_ids()
    wanted = request.args.get(ACCOUNT_PARAM, type=int)
    if wanted is not None:
        return wanted if wanted in ids else None
    return ids[-1] if ids else None                  # a bare URL: the latest sign-in


def with_account(url: str, user_id: int | None) -> str:
    """Add (or replace) ?acct= on a relative URL so it opens as `user_id`."""
    if not url or not url.startswith("/") or url.startswith("//"):
        return url
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query) if k != ACCOUNT_PARAM]
    if user_id is not None:
        query.append((ACCOUNT_PARAM, str(user_id)))
    return urlunsplit(("", "", parts.path, urlencode(query), parts.fragment))
