"""Wires the clock, session, audio path, stub driver, mixer, and epoch gate.

This is the v0.1 kernel entry used by the scenario player and the tests.
It does not open sockets and it does not load a model.
"""

from __future__ import annotations

from collections.abc import Mapping

from duplex_avatar.audio import AudioChunker, AudioRingBuffer
from duplex_avatar.clock import DeterministicClock
from duplex_avatar.driver import StubAvatarDriver
from duplex_avatar.gate import EpochGate
from duplex_avatar.metrics import RunMetrics
from duplex_avatar.mixer import TransitionMixer
from duplex_avatar.session import Session
from duplex_avatar.types import AudioChunk, ControlEvent, SessionState, VideoFrame


class Runtime:
    def __init__(
        self,
        *,
        fps: int = 25,
        chunk_ms: int = 20,
        sample_rate: int = 16000,
        settle_ms: int = 200,
        window_ms: int = 400,
        infer_ms: int = 8,
        driver: StubAvatarDriver | None = None,
    ) -> None:
        self.sample_rate = sample_rate
        self.chunk_ms = chunk_ms
        self.window_ms = window_ms
        self.clock = DeterministicClock()
        self.session = Session()
        self.chunker = AudioChunker(sample_rate, chunk_ms, epoch=0)
        self.ring = AudioRingBuffer(sample_rate, window_ms, epoch=0)
        self.driver = driver if driver is not None else StubAvatarDriver(infer_ms=infer_ms)
        self.mixer = TransitionMixer(fps=fps, settle_ms=settle_ms)
        self.gate = EpochGate()
        self.metrics = RunMetrics()
        self.pipeline_delay_ms = int(getattr(self.driver, "infer_ms", 0))
        self._turn_open = False
        self._speech_ready_pts = 0
        self._speech_end_pts = 0
        self._interrupt_started_pts: int | None = None

    def warmup(self, config: Mapping[str, object] | None = None) -> None:
        self.driver.warmup({} if config is None else config)

    def user_speech_start(self, pts_ms: int) -> None:
        self._at(pts_ms)
        self.session.apply(ControlEvent.USER_SPEECH_START, pts_ms=pts_ms)

    def user_speech_end(self, pts_ms: int) -> None:
        self._at(pts_ms)
        self.session.apply(ControlEvent.USER_SPEECH_END, pts_ms=pts_ms)

    def begin_agent_turn(self, pts_ms: int, *, epoch: int | None = None) -> int:
        self._at(pts_ms)
        new_epoch = self.session.apply(
            ControlEvent.AGENT_TURN_START, pts_ms=pts_ms, epoch=epoch
        )
        self._adopt_epoch(new_epoch, now_ms=pts_ms, count_cancel=False)
        self.metrics.start_turn(new_epoch, pts_ms)
        self._turn_open = True
        self._speech_ready_pts = pts_ms + self.pipeline_delay_ms
        self._speech_end_pts = pts_ms
        return new_epoch

    def end_agent_turn(self, pts_ms: int) -> None:
        self._at(pts_ms)
        self.session.apply(ControlEvent.AGENT_TURN_END, pts_ms=pts_ms)
        self._turn_open = False
        # Same epoch: drop any leftover queue without treating it as barge-in.
        self.driver.reset(self.session.epoch, now_ms=pts_ms)
        self.chunker.reset(self.session.epoch)

    def advance_to(self, pts_ms: int) -> None:
        """Move the clock forward and close an interrupt whose settle has elapsed."""
        self._at(pts_ms)

    def barge_in(self, pts_ms: int, *, new_epoch: int | None = None) -> int:
        self._at(pts_ms)
        old_epoch = self.session.epoch
        epoch = self.session.apply(ControlEvent.BARGE_IN, pts_ms=pts_ms, epoch=new_epoch)
        if epoch <= old_epoch:
            raise RuntimeError("barge-in failed to increase the epoch")
        self._turn_open = False
        cancelled = self._adopt_epoch(epoch, now_ms=pts_ms, count_cancel=True)
        self.metrics.cancelled_audio_bytes += cancelled
        self._interrupt_started_pts = pts_ms
        self.metrics.interrupt_started_pts = pts_ms
        return epoch

    def push_pcm(self, pcm16: bytes, *, epoch: int, pts_ms: int) -> int:
        """Chunk `pcm16` and queue it if `epoch` is current. Returns chunks queued."""
        if epoch != self.session.epoch:
            self.metrics.cancelled_audio_bytes += len(pcm16)
            return 0
        chunks = self.chunker.push(pcm16, epoch=epoch, start_pts_ms=pts_ms)
        return self._enqueue(chunks)

    def flush_audio(self) -> int:
        tail = self.chunker.flush()
        if tail is None:
            return 0
        if tail.epoch != self.session.epoch:
            self.metrics.cancelled_audio_bytes += len(tail.pcm16)
            return 0
        return self._enqueue([tail])

    def present(self, pts_ms: int) -> VideoFrame | None:
        """Present the frame at `pts_ms`, dropping anything from an older epoch."""
        self._at(pts_ms)
        epoch = self.session.epoch
        state = self.session.state
        raw = self.driver.pull_frame(pts_ms, epoch)
        if raw is not None:
            raw = self.gate.drop_if_stale(raw, epoch)
        expecting = self._expecting_speech(pts_ms)
        if expecting:
            self.metrics.frames_expected += 1
            if raw is None:
                self.metrics.frames_dropped += 1
            else:
                self.metrics.infer_times_ms.append(float(getattr(self.driver, "last_infer_ms", 0.0)))
        mixed = self.mixer.mix(pts_ms, state, epoch, raw)
        committed = self.gate.commit(mixed, epoch)
        self._sync_gate_metrics()
        if committed is None:
            return None
        self.metrics.frames_emitted += 1
        if committed.kind == "speech":
            self.metrics.note_speech_frame(committed.epoch, committed.pts_ms)
        return committed

    @property
    def frames(self) -> list[VideoFrame]:
        return self.gate.committed

    def _expecting_speech(self, pts_ms: int) -> bool:
        return (
            self._turn_open
            and self.session.state == SessionState.SPEAKING
            and self._speech_ready_pts <= pts_ms < self._speech_end_pts
        )

    def _enqueue(self, chunks: list[AudioChunk]) -> int:
        accepted = 0
        for chunk in chunks:
            if chunk.epoch != self.session.epoch:
                self.metrics.cancelled_audio_bytes += len(chunk.pcm16)
                continue
            self.ring.write(chunk)
            self.driver.push_audio(chunk)
            accepted += 1
            end = chunk.end_pts_ms
            if end > self._speech_end_pts:
                self._speech_end_pts = end
        return accepted

    def _adopt_epoch(self, epoch: int, *, now_ms: int, count_cancel: bool) -> int:
        pending = self.chunker.reset(epoch)
        self.ring.reset(epoch)
        cancelled = self.driver.reset(epoch, now_ms=now_ms)
        if count_cancel:
            return cancelled + pending
        return 0

    def _at(self, pts_ms: int) -> None:
        self.clock.seek(pts_ms)
        self._complete_interrupt_if_due()

    def _complete_interrupt_if_due(self) -> None:
        if self.session.state != SessionState.INTERRUPTING:
            return
        if self._interrupt_started_pts is None:
            return
        elapsed = self.clock.pts_ms - self._interrupt_started_pts
        if elapsed < self.mixer.settle_ms:
            return
        self.session.complete_interrupt(pts_ms=self.clock.pts_ms)
        self.metrics.interrupt_settle_ms = elapsed
        self._interrupt_started_pts = None

    def _sync_gate_metrics(self) -> None:
        self.metrics.old_epoch_frames_dropped = self.gate.old_epoch_frames_dropped
        self.metrics.old_epoch_leak_count = self.gate.old_epoch_leak_count
