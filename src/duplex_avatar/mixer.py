"""Transition mixer.

Idle and listen are generated loops. Speech frames pass through only when
they already belong to the current epoch. On barge-in the mixer holds
INTERRUPTING for `settle_ms` (150–300) and emits interrupt frames stamped
with the new epoch. The audio clock remains the master: this mixer does not
advance time.
"""

from __future__ import annotations

from duplex_avatar.types import SessionState, VideoFrame

MIN_SETTLE_MS = 150
MAX_SETTLE_MS = 300


class TransitionMixer:
    def __init__(self, fps: int = 25, settle_ms: int = 200) -> None:
        if fps <= 0:
            raise ValueError("fps must be positive")
        if 1000 % fps != 0:
            raise ValueError("fps must divide 1000 so the frame grid stays on integer milliseconds")
        if not MIN_SETTLE_MS <= settle_ms <= MAX_SETTLE_MS:
            raise ValueError(
                f"interrupt settle must be within {MIN_SETTLE_MS}–{MAX_SETTLE_MS} ms"
            )
        self.fps = fps
        self.frame_interval_ms = 1000 // fps
        self.settle_ms = settle_ms
        self._seq = 0

    def mix(
        self,
        pts_ms: int,
        state: SessionState,
        epoch: int,
        speech: VideoFrame | None,
    ) -> VideoFrame:
        if (
            state == SessionState.SPEAKING
            and speech is not None
            and speech.epoch == epoch
        ):
            return speech
        if state == SessionState.IDLE:
            kind = "idle"
        elif state == SessionState.INTERRUPTING:
            kind = "interrupt"
        else:
            # LISTENING, THINKING, and SPEAKING before the first ready frame
            # hold the listen loop. That hold is pipeline delay, not a drop.
            kind = "listen"
        self._seq += 1
        return VideoFrame(
            epoch=epoch,
            pts_ms=pts_ms,
            seq=self._seq,
            kind=kind,
            energy=0.0,
        )
