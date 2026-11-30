"""Deterministic stub AvatarDriver.

The stub turns queued PCM into frames by sampling RMS. It does not run a
lip-sync model, load weights, or use a GPU. `infer_ms` is a fixed pipeline
delay so time-to-first-frame and P95 infer time are measurable on the
simulated clock.
"""

from __future__ import annotations

from collections.abc import Mapping

from duplex_avatar.session import EpochError
from duplex_avatar.types import AudioChunk, VideoFrame
from duplex_avatar.wavutil import pcm_rms


class StubAvatarDriver:
    def __init__(self, infer_ms: int = 8) -> None:
        if infer_ms < 0:
            raise ValueError("infer_ms must be >= 0")
        self.infer_ms = infer_ms
        self.last_infer_ms = float(infer_ms)
        self._epoch = 0
        self._queue: list[AudioChunk] = []
        self._warm = False
        self._seq = 0

    @property
    def epoch(self) -> int:
        return self._epoch

    @property
    def queued_chunks(self) -> int:
        return len(self._queue)

    def warmup(self, config: Mapping[str, object]) -> None:
        self._warm = True
        self._config = dict(config)

    def push_audio(self, chunk: AudioChunk) -> None:
        if not self._warm:
            raise RuntimeError("warmup(config) is required before push_audio")
        if chunk.epoch != self._epoch:
            raise EpochError(
                f"refusing audio from epoch {chunk.epoch}; driver epoch is {self._epoch}"
            )
        self._queue.append(chunk)

    def pull_frame(self, pts_ms: int, epoch: int) -> VideoFrame | None:
        if not self._warm:
            raise RuntimeError("warmup(config) is required before pull_frame")
        if epoch != self._epoch:
            return None
        ready = [
            chunk
            for chunk in self._queue
            if chunk.epoch == epoch and chunk.pts_ms + self.infer_ms <= pts_ms
        ]
        if not ready:
            return None
        chunk = max(ready, key=lambda item: (item.pts_ms, item.seq))
        self.last_infer_ms = float(self.infer_ms)
        self._seq += 1
        return VideoFrame(
            epoch=epoch,
            pts_ms=pts_ms,
            seq=self._seq,
            kind="speech",
            energy=pcm_rms(chunk.pcm16),
        )

    def reset(self, new_epoch: int, *, now_ms: int = 0) -> int:
        """Clear the queue and adopt `new_epoch`.

        Returns PCM bytes whose chunk start is at or after `now_ms`. Those
        samples were queued and had not started presentation. Already
        presented audio is cleared too, so it cannot be read by the new
        epoch, but it is not included in the returned count.
        """
        if new_epoch < self._epoch:
            raise EpochError(f"driver epoch cannot go backwards ({new_epoch} < {self._epoch})")
        cancelled = self.cancelled_bytes(now_ms)
        self._queue.clear()
        self._epoch = new_epoch
        return cancelled

    def cancelled_bytes(self, now_ms: int) -> int:
        return sum(len(chunk.pcm16) for chunk in self._queue if chunk.pts_ms >= now_ms)
