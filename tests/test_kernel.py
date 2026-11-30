"""Clock, session transitions, chunker, and sliding window."""

from __future__ import annotations

import pytest

from duplex_avatar.audio import AudioChunker, AudioRingBuffer
from duplex_avatar.clock import ClockError, DeterministicClock
from duplex_avatar.session import EpochError, Session, SessionTransitionError
from duplex_avatar.types import AudioChunk, ControlEvent, SessionState


def test_clock_is_monotonic() -> None:
    clock = DeterministicClock()
    assert clock.advance(20) == 20
    assert clock.seek(20) == 20
    assert clock.seek(50) == 50
    with pytest.raises(ClockError):
        clock.seek(49)
    with pytest.raises(ClockError):
        clock.advance(-1)


def test_legal_conversation_and_epoch_increases_only_on_new_generations() -> None:
    session = Session()
    assert session.state is SessionState.IDLE
    assert session.epoch == 0

    session.apply(ControlEvent.USER_SPEECH_START, pts_ms=0)
    assert session.state is SessionState.LISTENING
    assert session.epoch == 0

    session.apply(ControlEvent.USER_SPEECH_END, pts_ms=400)
    assert session.state is SessionState.THINKING

    assert session.apply(ControlEvent.AGENT_TURN_START, pts_ms=500, epoch=1) == 1
    assert session.state is SessionState.SPEAKING

    assert session.apply(ControlEvent.BARGE_IN, pts_ms=900, epoch=2) == 2
    assert session.state is SessionState.INTERRUPTING

    session.complete_interrupt(pts_ms=1100)
    assert session.state is SessionState.LISTENING
    assert session.epoch == 2

    assert session.apply(ControlEvent.AGENT_TURN_START, pts_ms=1500) == 3
    session.apply(ControlEvent.AGENT_TURN_END, pts_ms=2000)
    assert session.state is SessionState.IDLE
    assert session.epoch == 3


def test_illegal_transitions_and_non_increasing_epochs_are_rejected() -> None:
    session = Session()
    with pytest.raises(SessionTransitionError):
        session.apply(ControlEvent.BARGE_IN, pts_ms=0, epoch=1)
    with pytest.raises(SessionTransitionError):
        session.complete_interrupt(pts_ms=0)

    session.apply(ControlEvent.USER_SPEECH_START, pts_ms=0)
    session.apply(ControlEvent.AGENT_TURN_START, pts_ms=0, epoch=1)
    with pytest.raises(EpochError):
        session.apply(ControlEvent.BARGE_IN, pts_ms=10, epoch=1)
    with pytest.raises(EpochError):
        session.apply(ControlEvent.BARGE_IN, pts_ms=10, epoch=0)
    with pytest.raises(SessionTransitionError):
        session.apply(ControlEvent.AGENT_TURN_START, pts_ms=10, epoch=2)


def test_listening_start_is_idempotent() -> None:
    session = Session()
    session.apply(ControlEvent.USER_SPEECH_START, pts_ms=0)
    session.apply(ControlEvent.USER_SPEECH_START, pts_ms=10)
    assert session.state is SessionState.LISTENING
    assert session.epoch == 0


def test_chunker_stamps_epoch_and_drops_tail_on_reset() -> None:
    chunker = AudioChunker(sample_rate=16000, chunk_ms=20, epoch=1)
    full = b"\x01\x00" * 320
    chunks = chunker.push(full + full, epoch=1, start_pts_ms=1200)
    assert [chunk.pts_ms for chunk in chunks] == [1200, 1220]
    assert all(chunk.epoch == 1 for chunk in chunks)
    assert chunker.pending_bytes == 0

    partial = b"\x02\x00" * 10
    assert chunker.push(partial, epoch=1, start_pts_ms=1240) == []
    assert chunker.pending_bytes == 20
    assert chunker.reset(2) == 20
    assert chunker.epoch == 2
    assert chunker.flush() is None
    assert chunker.push(full, epoch=1, start_pts_ms=0) == []


def test_ring_keeps_only_the_current_epoch_window() -> None:
    ring = AudioRingBuffer(sample_rate=16000, window_ms=40, epoch=1)
    chunk = AudioChunk(
        epoch=1,
        seq=0,
        pts_ms=0,
        sample_rate=16000,
        pcm16=b"\x01\x00" * 16000,  # 1 second, far past a 40 ms window
    )
    assert ring.write(chunk) is True
    assert len(ring) == 16000 * 40 // 1000

    other = AudioChunk(
        epoch=2, seq=0, pts_ms=0, sample_rate=16000, pcm16=b"\x7f\x00" * 320
    )
    assert ring.write(other) is False
    assert len(ring) == 640

    ring.reset(3)
    assert ring.epoch == 3
    assert len(ring) == 0
    assert ring.snapshot() == b""
