"""Tiny in-process event bus (Observer pattern).

Services *publish* what happened ("request approved"); listeners decide what to
do about it (write a notification today, send an e-mail tomorrow). The borrow
service never needs to know who is listening.
"""

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class BorrowEvent:
    name: str                 # "requested" or the action value, e.g. "approve"
    request: dict             # snapshot of the borrow request incl. item/owner info
    actor_id: int
    extra: dict = field(default_factory=dict)


class EventListener(Protocol):
    def handle(self, event: BorrowEvent) -> None: ...


class EventBus:
    def __init__(self) -> None:
        self._listeners: list[EventListener] = []

    def subscribe(self, listener: EventListener) -> None:
        self._listeners.append(listener)

    def publish(self, event: BorrowEvent) -> None:
        for listener in self._listeners:
            listener.handle(event)
