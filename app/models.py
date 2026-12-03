"""Domain constants shared across layers."""

from enum import Enum


class RequestStatus(str, Enum):
    PENDING = "PENDING"        # borrower asked, owner has not decided
    APPROVED = "APPROVED"      # owner said yes, item not yet handed over
    BORROWED = "BORROWED"      # item is with the borrower
    RETURNED = "RETURNED"      # owner confirmed the item came back (final)
    REJECTED = "REJECTED"      # owner said no (final)
    CANCELLED = "CANCELLED"    # withdrawn before hand-over (final)


class RequestAction(str, Enum):
    APPROVE = "approve"
    REJECT = "reject"
    CANCEL = "cancel"
    HANDOVER = "handover"
    RETURN = "return"
    # Actions that keep the status but change the loan:
    REPORT_RETURN = "report_return"            # borrower: "I've given it back" (early or on time)
    REQUEST_EXTENSION = "request_extension"    # borrower: "can I keep it until ...?"
    APPROVE_EXTENSION = "approve_extension"    # owner: yes, new return date
    DECLINE_EXTENSION = "decline_extension"    # owner: no, keep the old date


class Role(str, Enum):
    """Who is acting on a borrow request."""

    OWNER = "owner"
    BORROWER = "borrower"


# Statuses that reserve the item for the requested dates.
BLOCKING_STATUSES = (RequestStatus.APPROVED.value, RequestStatus.BORROWED.value)

CATEGORIES = [
    "Books & Notes",
    "Electronics",
    "Tools & DIY",
    "Sports & Outdoors",
    "Kitchen & Home",
    "Calculators & Stationery",
    "Other",
]

# Emoji + colour hue so each category is recognisable at a glance in the UI.
CATEGORY_STYLE = {
    "Books & Notes": ("📚", 28),
    "Electronics": ("🔌", 210),
    "Tools & DIY": ("🔧", 18),
    "Sports & Outdoors": ("🏸", 140),
    "Kitchen & Home": ("🍳", 45),
    "Calculators & Stationery": ("🧮", 265),
    "Other": ("📦", 190),
}

CONDITIONS = ["New", "Like new", "Good", "Fair"]

MAX_LOAN_DAYS = 180       # longest loan an owner can allow (about a semester)
