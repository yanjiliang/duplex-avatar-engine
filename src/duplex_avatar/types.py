"""Shared contracts for the v0.1 runtime.

The Python `AvatarDriver` protocol is the plugin surface. A TypeScript sketch
of the same contract lives in `docs/avatar_driver.ts` for a future adapter.
This package does not ship a TypeScript runtime.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Literal, Mapping, Protocol

FrameKind = Literal["speech", "idle", "listen", "interrupt"]


class SessionState(Enum):
    IDLE = "IDLE"
    LISTENING = "LISTENING"
    THINKING = "THINKING"
    SPEAKING = "SPEAKING"
    INTERRUPTING = "INTERRUPTING"


class ControlEvent(Enum):
    USER_SPEECH_START = "user_speech_start"
    USER_SPEECH_END = "user_speech_end"
    AGENT_TURN_START = "agent_turn_start"
    BARGE_IN = "barge_in"
    AGENT_TURN_END = "agent_turn_end"


@dataclass(frozen=True)
class AudioChunk:
    """One chunk of agent audio owned by a single epoch.

    `pcm16` is little-endian signed 16-bit mono. `pts_ms` is the presentation
    time of the first sample on the audio-master clock.
    """

    epoch: int
    seq: int
    pts_ms: int
    sample_rate: int
    pcm16: bytes

    def __post_init__(self) -> None:
        if self.epoch < 0:
            raise ValueError("epoch must be >= 0")
        if self.seq < 0:
            raise ValueError("seq must be >= 0")
        if self.pts_ms < 0:
            raise ValueError("pts_ms must be >= 0")
        if self.sample_rate <= 0:
            raise ValueError("sample_rate must be positive")
        if len(self.pcm16) % 2 != 0:
            raise ValueError("pcm16 length must be even")

    @property
    def duration_ms(self) -> int:
        samples = len(self.pcm16) // 2
        return (samples * 1000) // self.sample_rate

    @property
    def end_pts_ms(self) -> int:
        return self.pts_ms + self.duration_ms


@dataclass(frozen=True)
class VideoFrame:
    """A presented frame.

    `energy` is the stub driver's RMS of the audio chunk it sampled, in
    [0, 1]. It is a pipeline debug signal, not a viseme and not lip-sync.
    Loop frames (idle, listen, interrupt) use 0.
    """

    epoch: int
    pts_ms: int
    seq: int
    kind: FrameKind
    energy: float


class AvatarDriver(Protocol):
    """Model adapter. v0.1 ships only `StubAvatarDriver`.

    `reset` aborts in-flight work for every epoch other than `new_epoch`
    and clears the driver queue. Implementations must not return a frame
    whose epoch differs from the epoch passed to `pull_frame`. The runtime
    still drops mismatches; a driver that leaks is a bug, not a feature.
    """

    def warmup(self, config: Mapping[str, object]) -> None:
        """Prepare the adapter. No weights are loaded in v0.1."""

    def push_audio(self, chunk: AudioChunk) -> None:
        """Enqueue one chunk. The chunk's epoch is part of the data."""

    def pull_frame(self, pts_ms: int, epoch: int) -> VideoFrame | None:
        """Return the frame for `epoch` at `pts_ms`, or None if it is not ready."""

    def reset(self, new_epoch: int, *, now_ms: int = 0) -> int:
        """Abort in-flight inference, clear the queue, and adopt `new_epoch`.

        `now_ms` is the audio-master time of the cancel. The return value is
        PCM bytes whose chunks had not started yet (`pts_ms >= now_ms`).
        `reset(new_epoch)` still clears the queue when the caller does not
        care about that split.
        """
