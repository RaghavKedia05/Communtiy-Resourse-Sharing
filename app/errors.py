"""Domain exceptions.

Services raise these; the web layer turns them into flash messages / HTTP codes.
Keeping them framework-free means the business logic never imports Flask.
"""


class DomainError(Exception):
    """Base class for all expected, user-facing errors."""

    http_status = 400


class ValidationError(DomainError):
    """Input data is missing or invalid."""


class NotFoundError(DomainError):
    http_status = 404


class PermissionDeniedError(DomainError):
    http_status = 403


class InvalidTransitionError(DomainError):
    """A borrow request cannot move to the requested status."""

    http_status = 409


class ConflictError(DomainError):
    """The action clashes with existing data (e.g. overlapping booking)."""

    http_status = 409
