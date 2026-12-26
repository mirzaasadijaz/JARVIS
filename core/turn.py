"""Who is asking, from where, and how much time is left: the context of one agent turn.

The runner sets it, the policy middleware reads it. Anything that runs without
a turn is treated as an unknown contact, which is the least privileged case.
"""

import time
from contextvars import ContextVar
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Optional


class Principal(str, Enum):
    OWNER = "owner"  # you: the terminal, the PIN-unlocked voice loop, or your own WhatsApp number
    CONTACT = "contact"  # anyone else


class Channel(str, Enum):
    TERMINAL = "terminal"
    VOICE = "voice"
    WHATSAPP = "whatsapp"


class TurnTimeout(RuntimeError):
    """The whole turn used up its time budget."""


@dataclass
class ToolEvent:
    tool: str
    status: str  # start | ok | error | denied | timeout
    seconds: float = 0.0


@dataclass
class Turn:
    principal: Principal = Principal.CONTACT
    channel: Channel = Channel.WHATSAPP
    deadline: float = float("inf")  # time.monotonic() value
    on_event: Optional[Callable[[ToolEvent], None]] = None
    events: list = field(default_factory=list)
    repeats: dict = field(default_factory=dict)  # (tool, args) -> times called this turn

    def remaining(self) -> float:
        return self.deadline - time.monotonic()

    def emit(self, event: ToolEvent) -> None:
        if event.status != "start":
            self.events.append(event)
        if self.on_event is not None:
            try:
                self.on_event(event)
            except Exception:  # noqa: BLE001 - a broken status display must not break the turn
                pass


_current: ContextVar[Optional[Turn]] = ContextVar("jarvis_turn", default=None)


def current_turn() -> Turn:
    return _current.get() or Turn()


def set_turn(turn: Turn):
    return _current.set(turn)


def reset_turn(token) -> None:
    _current.reset(token)
