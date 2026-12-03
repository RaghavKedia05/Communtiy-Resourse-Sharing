"""Borrow-request lifecycle (State pattern, table-driven).

    PENDING --approve(owner)--> APPROVED --handover(owner)--> BORROWED --return(owner)--> RETURNED
       |                           |
       |--reject(owner)--> REJECTED |--cancel(owner|borrower)--> CANCELLED
       |--cancel(borrower)--> CANCELLED

Every legal move lives in ONE table. Adding a state (e.g. DISPUTED) means adding
rows here, not hunting for if/else chains across routes and services.
"""

from dataclasses import dataclass

from .errors import InvalidTransitionError, PermissionDeniedError
from .models import RequestAction as A
from .models import RequestStatus as S
from .models import Role


@dataclass(frozen=True)
class Transition:
    target: S
    allowed_roles: frozenset


_TRANSITIONS: dict[tuple[S, A], Transition] = {
    (S.PENDING, A.APPROVE): Transition(S.APPROVED, frozenset({Role.OWNER})),
    (S.PENDING, A.REJECT): Transition(S.REJECTED, frozenset({Role.OWNER})),
    (S.PENDING, A.CANCEL): Transition(S.CANCELLED, frozenset({Role.BORROWER})),
    (S.APPROVED, A.HANDOVER): Transition(S.BORROWED, frozenset({Role.OWNER})),
    (S.APPROVED, A.CANCEL): Transition(S.CANCELLED, frozenset({Role.OWNER, Role.BORROWER})),
    (S.BORROWED, A.RETURN): Transition(S.RETURNED, frozenset({Role.OWNER})),
}


class BorrowStateMachine:
    """Answers 'can this role do this action now?' and 'what is the next state?'."""

    @staticmethod
    def next_status(current: S, action: A, role: Role) -> S:
        transition = _TRANSITIONS.get((S(current), A(action)))
        if transition is None:
            raise InvalidTransitionError(
                f"Cannot '{A(action).value}' a request that is {S(current).value.lower()}."
            )
        if role not in transition.allowed_roles:
            raise PermissionDeniedError(
                f"Only the {' or '.join(sorted(r.value for r in transition.allowed_roles))} "
                f"can '{A(action).value}' this request."
            )
        return transition.target

    @staticmethod
    def available_actions(current: S, role: Role) -> list[A]:
        """Used by the UI to show only the buttons that make sense."""
        return [
            action
            for (state, action), t in _TRANSITIONS.items()
            if state == S(current) and role in t.allowed_roles
        ]

    @staticmethod
    def is_final(status: S) -> bool:
        return not any(state == S(status) for state, _ in _TRANSITIONS)
