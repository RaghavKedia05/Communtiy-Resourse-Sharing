"""Borrow-request lifecycle (State pattern, table-driven).

    PENDING --approve(owner)--> APPROVED --handover(owner)--> BORROWED --return(owner)--> RETURNED
       |                           |
       |--reject(owner)--> REJECTED |--cancel(owner|borrower)--> CANCELLED
       |--cancel(borrower)--> CANCELLED

While APPROVED or BORROWED the borrower can ask for more time and the owner can
approve or decline it; while BORROWED the borrower can report that they gave the
item back (the owner still confirms the return). These keep the same status, so
they are rows whose target is the current state.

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
    (S.BORROWED, A.REPORT_RETURN): Transition(S.BORROWED, frozenset({Role.BORROWER})),
}

# Asking for more time works the same way before and after hand-over.
for _state in (S.APPROVED, S.BORROWED):
    _TRANSITIONS[(_state, A.REQUEST_EXTENSION)] = Transition(_state, frozenset({Role.BORROWER}))
    _TRANSITIONS[(_state, A.APPROVE_EXTENSION)] = Transition(_state, frozenset({Role.OWNER}))
    _TRANSITIONS[(_state, A.DECLINE_EXTENSION)] = Transition(_state, frozenset({Role.OWNER}))


class BorrowStateMachine:
    """Answers 'can this role do this action now?' and 'what is the next state?'."""

    @staticmethod
    def next_status(current: S, action: A, role: Role) -> S:
        transition = _TRANSITIONS.get((S(current), A(action)))
        if transition is None:
            raise InvalidTransitionError(
                f"Cannot {A(action).value.replace('_', ' ')} a request that is {S(current).value.lower()}."
            )
        if role not in transition.allowed_roles:
            raise PermissionDeniedError(
                f"Only the {' or '.join(sorted(r.value for r in transition.allowed_roles))} "
                f"can {A(action).value.replace('_', ' ')} this request."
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
