import pytest

from app.errors import InvalidTransitionError, PermissionDeniedError
from app.models import RequestAction as A
from app.models import RequestStatus as S
from app.models import Role
from app.state_machine import BorrowStateMachine as SM


@pytest.mark.parametrize("current, action, role, expected", [
    (S.PENDING, A.APPROVE, Role.OWNER, S.APPROVED),
    (S.PENDING, A.REJECT, Role.OWNER, S.REJECTED),
    (S.PENDING, A.CANCEL, Role.BORROWER, S.CANCELLED),
    (S.APPROVED, A.HANDOVER, Role.OWNER, S.BORROWED),
    (S.APPROVED, A.CANCEL, Role.OWNER, S.CANCELLED),
    (S.APPROVED, A.CANCEL, Role.BORROWER, S.CANCELLED),
    (S.BORROWED, A.RETURN, Role.OWNER, S.RETURNED),
])
def test_valid_transitions(current, action, role, expected):
    assert SM.next_status(current, action, role) == expected


@pytest.mark.parametrize("current, action", [
    (S.PENDING, A.RETURN),          # can't return what was never handed over
    (S.PENDING, A.HANDOVER),        # must be approved first
    (S.BORROWED, A.CANCEL),         # item is already out - must be returned
    (S.RETURNED, A.APPROVE),        # final state
    (S.REJECTED, A.APPROVE),        # final state
])
def test_invalid_transitions(current, action):
    with pytest.raises(InvalidTransitionError):
        SM.next_status(current, action, Role.OWNER)


def test_wrong_role_is_denied():
    with pytest.raises(PermissionDeniedError):
        SM.next_status(S.PENDING, A.APPROVE, Role.BORROWER)   # borrower approving own request
    with pytest.raises(PermissionDeniedError):
        SM.next_status(S.BORROWED, A.RETURN, Role.BORROWER)   # only owner confirms receipt


def test_available_actions_per_role():
    assert set(SM.available_actions(S.PENDING, Role.OWNER)) == {A.APPROVE, A.REJECT}
    assert SM.available_actions(S.PENDING, Role.BORROWER) == [A.CANCEL]
    assert SM.available_actions(S.BORROWED, Role.BORROWER) == []
    assert SM.available_actions(S.RETURNED, Role.OWNER) == []


def test_final_states():
    assert all(SM.is_final(s) for s in (S.RETURNED, S.REJECTED, S.CANCELLED))
    assert not any(SM.is_final(s) for s in (S.PENDING, S.APPROVED, S.BORROWED))
