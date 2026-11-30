"""Old-epoch audio and frames are discarded, and the leak count stays 0."""

from __future__ import annotations

import pytest

from duplex_avatar.driver import StubAvatarDriver
from duplex_avatar.gate import EpochGate
from duplex_avatar.runtime import Runtime
from duplex_avatar.session import EpochError
from duplex_avatar.types import AudioChunk, VideoFrame


def test_epoch_gate_drops_stale_frames_without_counting_a_leak() -> None:
    gate = EpochGate()
    stale = VideoFrame(epoch=1, pts_ms=2880, seq=1, kind="speech", energy=0.4)
    fresh = VideoFrame(epoch=2, pts_ms=2880, seq=2, kind="interrupt", energy=0.0)

    assert gate.commit(stale, current_epoch=2) is None
    assert gate.commit(fresh, current_epoch=2) is fresh
    assert gate.old_epoch_frames_dropped == 1
    assert gate.old_epoch_leak_count == 0
    assert [frame.epoch for frame in gate.committed] == [2]


def test_stub_reset_clears_the_queue_and_refuses_the_old_epoch() -> None:
    driver = StubAvatarDriver(infer_ms=8)
    driver.warmup({"avatar": "demo"})
    driver.reset(1, now_ms=0)
    pcm = (b"\x10\x00" * 320)
    for index, pts in enumerate((1200, 2840, 2860, 3180)):
        driver.push_audio(
            AudioChunk(epoch=1, seq=index, pts_ms=pts, sample_rate=16000, pcm16=pcm)
        )
    assert driver.queued_chunks == 4

    cancelled = driver.reset(2, now_ms=2850)
    assert cancelled == 2 * len(pcm)
    assert driver.queued_chunks == 0
    assert driver.epoch == 2
    assert driver.pull_frame(3000, 1) is None
    assert driver.pull_frame(3000, 2) is None
    with pytest.raises(EpochError):
        driver.push_audio(
            AudioChunk(epoch=1, seq=9, pts_ms=3000, sample_rate=16000, pcm16=pcm)
        )


class _LeakyDriver:
    """Ignores the spirit of reset and keeps returning the previous epoch."""

    infer_ms = 0
    last_infer_ms = 0.0

    def __init__(self) -> None:
        self._epoch = 0
        self._queue: list[AudioChunk] = []
        self._stale: list[AudioChunk] = []
        self._warm = False

    def warmup(self, config: object) -> None:
        self._warm = True

    def push_audio(self, chunk: AudioChunk) -> None:
        self._queue.append(chunk)

    def pull_frame(self, pts_ms: int, epoch: int) -> VideoFrame | None:
        del epoch
        source = self._stale if self._stale else self._queue
        if not source:
            return None
        chunk = source.pop(0) if source is self._stale else source[0]
        return VideoFrame(
            epoch=chunk.epoch,
            pts_ms=pts_ms,
            seq=chunk.seq,
            kind="speech",
            energy=0.5,
        )

    def reset(self, new_epoch: int, *, now_ms: int = 0) -> int:
        del now_ms
        self._stale.extend(self._queue)
        self._queue.clear()
        self._epoch = new_epoch
        return 0


def test_runtime_drops_frames_from_a_driver_that_ignores_reset() -> None:
    runtime = Runtime(driver=_LeakyDriver(), fps=25, settle_ms=200)
    runtime.warmup({})
    runtime.user_speech_start(0)
    runtime.begin_agent_turn(1000, epoch=1)
    runtime.push_pcm(b"\x10\x00" * 3200, epoch=1, pts_ms=1000)
    runtime.flush_audio()

    first = runtime.present(1000)
    assert first is not None
    assert first.epoch == 1
    assert first.kind == "speech"

    assert runtime.barge_in(1400, new_epoch=2) == 2
    assert runtime.session.epoch == 2
    assert runtime.ring.epoch == 2
    assert len(runtime.ring) == 0

    leaked: list[VideoFrame] = []
    for pts in range(1440, 1600, 40):
        frame = runtime.present(pts)
        assert frame is not None
        if frame.epoch == 1 or frame.kind == "speech":
            leaked.append(frame)
        assert frame.epoch == 2
        assert frame.kind == "interrupt"

    settled = runtime.present(1640)
    assert settled is not None
    assert settled.epoch == 2
    assert settled.kind == "listen"
    assert leaked == []
    assert runtime.metrics.old_epoch_frames_dropped > 0
    assert runtime.gate.old_epoch_leak_count == 0
    assert runtime.metrics.old_epoch_leak_count == 0
    assert all(frame.epoch != 1 or frame.pts_ms < 1400 for frame in runtime.frames)


def test_pcm_from_the_old_epoch_is_not_forwarded_after_barge_in() -> None:
    runtime = Runtime(fps=25, settle_ms=200)
    runtime.warmup({})
    runtime.user_speech_start(0)
    runtime.begin_agent_turn(0, epoch=1)
    chunk = b"\x01\x00" * 320
    assert runtime.push_pcm(chunk, epoch=1, pts_ms=0) == 1
    runtime.barge_in(20, new_epoch=2)

    stale = b"\x02\x00" * 320
    assert runtime.push_pcm(stale, epoch=1, pts_ms=40) == 0
    assert runtime.driver.queued_chunks == 0
    assert runtime.metrics.cancelled_audio_bytes >= len(stale)
