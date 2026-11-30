"""Session state machine and epoch ownership.

Each epoch owns one generation of agent audio, inference, and frames. A
barge-in or a new agent turn replaces that generation by moving to a strictly
greater epoch. The previous epoch is then dead: callers discard its in-flight
work instead of draining it.
"""

from __future__ import annotations

from dataclasses import dataclass

from duplex_avatar.types import ControlEvent, SessionState


class SessionTransitionError(ValueError):
    """The control event is not legal in the current state."""


class EpochError(ValueError):
    """An epoch was not strictly greater than the current epoch."""


@dataclass(frozen=True)
class TransitionRecord:
    pts_ms: int
    event: str
    from_state: SessionState
    to_state: SessionState
    epoch: int


# Legal control-event edges. Interrupt settle is not a control event; it is
# `Session.complete_interrupt`, which runs when the mixer window elapses.
_LEGAL: dict[tuple[SessionState, ControlEvent], SessionState] = {
    (SessionState.IDLE, ControlEvent.USER_SPEECH_START): SessionState.LISTENING,
    (SessionState.LISTENING, ControlEvent.USER_SPEECH_START): SessionState.LISTENING,
    (SessionState.LISTENING, ControlEvent.USER_SPEECH_END): SessionState.THINKING,
    (SessionState.LISTENING, ControlEvent.AGENT_TURN_START): SessionState.SPEAKING,
    (SessionState.THINKING, ControlEvent.AGENT_TURN_START): SessionState.SPEAKING,
    (SessionState.SPEAKING, ControlEvent.BARGE_IN): SessionState.INTERRUPTING,
    (SessionState.THINKING, ControlEvent.BARGE_IN): SessionState.INTERRUPTING,
    (SessionState.SPEAKING, ControlEvent.AGENT_TURN_END): SessionState.IDLE,
}


class Session:
    """Owns the current state and the monotonic epoch. Nothing else does."""

    def __init__(self) -> None:
        self.state = SessionState.IDLE
        self.epoch = 0
        self.history: list[TransitionRecord] = []

    def apply(
        self,
        event: ControlEvent,
        *,
        pts_ms: int,
        epoch: int | None = None,
    ) -> int:
        key = (self.state, event)
        if key not in _LEGAL:
            raise SessionTransitionError(
                f"{event.value} is not legal from {self.state.value}"
            )
        new_state = _LEGAL[key]
        new_epoch = self.epoch
        if event in (ControlEvent.BARGE_IN, ControlEvent.AGENT_TURN_START):
            new_epoch = self._next_epoch(epoch)
        self.history.append(
            TransitionRecord(
                pts_ms=pts_ms,
                event=event.value,
                from_state=self.state,
                to_state=new_state,
                epoch=new_epoch,
            )
        )
        self.state = new_state
        self.epoch = new_epoch
        return self.epoch

    def complete_interrupt(self, *, pts_ms: int) -> None:
        """Leave INTERRUPTING for LISTENING without changing the epoch.

        The caller (the mixer) decides when the settle window has elapsed.
        """
        if self.state != SessionState.INTERRUPTING:
            raise SessionTransitionError(
                f"interrupt settle is not legal from {self.state.value}"
            )
        self.history.append(
            TransitionRecord(
                pts_ms=pts_ms,
                event="interrupt_settled",
                from_state=SessionState.INTERRUPTING,
                to_state=SessionState.LISTENING,
                epoch=self.epoch,
            )
        )
        self.state = SessionState.LISTENING

    def _next_epoch(self, requested: int | None) -> int:
        new_epoch = self.epoch + 1 if requested is None else requested
        if new_epoch <= self.epoch:
            raise EpochError(f"epoch must increase: {new_epoch} <= {self.epoch}")
        return new_epoch
