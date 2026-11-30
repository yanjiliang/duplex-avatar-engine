"""Model-agnostic full-duplex avatar streaming kernel, v0.1.

The kernel owns the clock, the session state machine, and epoch barge-in.
`StubAvatarDriver` is a deterministic stand-in. A real lip-sync model and
WebRTC are not included.
"""

from duplex_avatar.clock import DeterministicClock
from duplex_avatar.driver import StubAvatarDriver
from duplex_avatar.gate import EpochGate
from duplex_avatar.runtime import Runtime
from duplex_avatar.session import EpochError, Session, SessionTransitionError
from duplex_avatar.types import AudioChunk, AvatarDriver, ControlEvent, SessionState, VideoFrame

__version__ = "0.1.0"

__all__ = [
    "AudioChunk",
    "AvatarDriver",
    "ControlEvent",
    "DeterministicClock",
    "EpochError",
    "EpochGate",
    "Runtime",
    "Session",
    "SessionState",
    "SessionTransitionError",
    "StubAvatarDriver",
    "VideoFrame",
    "__version__",
]
