"""Interrupt settle bounds and loop vs speech selection."""

from __future__ import annotations

import pytest

from duplex_avatar.mixer import TransitionMixer
from duplex_avatar.types import SessionState, VideoFrame


def test_settle_must_stay_inside_150_to_300() -> None:
    TransitionMixer(settle_ms=150)
    TransitionMixer(settle_ms=300)
    TransitionMixer(settle_ms=200)
    with pytest.raises(ValueError):
        TransitionMixer(settle_ms=149)
    with pytest.raises(ValueError):
        TransitionMixer(settle_ms=301)


def test_mixer_passes_current_epoch_speech_and_holds_listen_until_then() -> None:
    mixer = TransitionMixer(fps=25, settle_ms=200)
    speech = VideoFrame(epoch=1, pts_ms=1240, seq=1, kind="speech", energy=0.2)
    held = mixer.mix(1200, SessionState.SPEAKING, 1, None)
    assert held.kind == "listen"
    assert held.epoch == 1
    assert mixer.mix(1240, SessionState.SPEAKING, 1, speech) is speech


def test_mixer_does_not_emit_a_foreign_epoch_as_speech() -> None:
    mixer = TransitionMixer()
    stale = VideoFrame(epoch=1, pts_ms=2880, seq=4, kind="speech", energy=0.9)
    frame = mixer.mix(2880, SessionState.INTERRUPTING, 2, stale)
    assert frame.kind == "interrupt"
    assert frame.epoch == 2
