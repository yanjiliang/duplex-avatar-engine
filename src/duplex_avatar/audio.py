"""Chunker and epoch-scoped sliding window.

The chunker slices PCM into fixed `chunk_ms` blocks and stamps each block
with the epoch that owns it. On an epoch change the unflushed tail is
dropped, not flushed into the new epoch.

The ring buffer keeps at most `window_ms` of the current epoch. Writes from
any other epoch are ignored, and `reset` clears the window before the new
epoch can read it.
"""

from __future__ import annotations

import array

from duplex_avatar.types import AudioChunk


class AudioChunker:
    def __init__(self, sample_rate: int, chunk_ms: int, epoch: int = 0) -> None:
        if sample_rate <= 0:
            raise ValueError("sample_rate must be positive")
        if chunk_ms <= 0:
            raise ValueError("chunk_ms must be positive")
        if (sample_rate * chunk_ms) % 1000 != 0:
            raise ValueError("chunk_ms must yield a whole number of samples")
        self.sample_rate = sample_rate
        self.chunk_ms = chunk_ms
        self.samples_per_chunk = sample_rate * chunk_ms // 1000
        self._epoch = epoch
        self._buf = bytearray()
        self._seq = 0
        self._next_pts_ms: int | None = None

    @property
    def epoch(self) -> int:
        return self._epoch

    @property
    def pending_bytes(self) -> int:
        return len(self._buf)

    def reset(self, new_epoch: int) -> int:
        """Drop the unflushed tail and adopt `new_epoch`. Returns bytes dropped."""
        dropped = len(self._buf)
        self._buf.clear()
        self._epoch = new_epoch
        self._seq = 0
        self._next_pts_ms = None
        return dropped

    def push(self, pcm16: bytes, *, epoch: int, start_pts_ms: int) -> list[AudioChunk]:
        if epoch != self._epoch:
            return []
        if len(pcm16) % 2 != 0:
            raise ValueError("pcm16 length must be even")
        if not self._buf:
            self._next_pts_ms = start_pts_ms
        self._buf.extend(pcm16)
        return self._drain_full_chunks()

    def flush(self) -> AudioChunk | None:
        """Emit a short final chunk. Empty after an epoch reset."""
        if not self._buf or self._next_pts_ms is None:
            return None
        raw = bytes(self._buf)
        pts = self._next_pts_ms
        seq = self._seq
        self._buf.clear()
        self._seq += 1
        self._next_pts_ms = pts + (len(raw) // 2 * 1000) // self.sample_rate
        return AudioChunk(
            epoch=self._epoch,
            seq=seq,
            pts_ms=pts,
            sample_rate=self.sample_rate,
            pcm16=raw,
        )

    def _drain_full_chunks(self) -> list[AudioChunk]:
        nbytes = self.samples_per_chunk * 2
        chunks: list[AudioChunk] = []
        assert self._next_pts_ms is not None
        while len(self._buf) >= nbytes:
            raw = bytes(self._buf[:nbytes])
            del self._buf[:nbytes]
            chunks.append(
                AudioChunk(
                    epoch=self._epoch,
                    seq=self._seq,
                    pts_ms=self._next_pts_ms,
                    sample_rate=self.sample_rate,
                    pcm16=raw,
                )
            )
            self._seq += 1
            self._next_pts_ms += self.chunk_ms
        return chunks


class AudioRingBuffer:
    """Sliding window of PCM for the current epoch only."""

    def __init__(self, sample_rate: int, window_ms: int, epoch: int = 0) -> None:
        if sample_rate <= 0 or window_ms <= 0:
            raise ValueError("sample_rate and window_ms must be positive")
        self.sample_rate = sample_rate
        self.window_ms = window_ms
        self.window_samples = max(1, sample_rate * window_ms // 1000)
        self.epoch = epoch
        self._samples: array.array[int] = array.array("h")

    def reset(self, new_epoch: int) -> None:
        self._samples = array.array("h")
        self.epoch = new_epoch

    def write(self, chunk: AudioChunk) -> bool:
        """Append `chunk` when its epoch matches. Returns whether it was kept."""
        if chunk.epoch != self.epoch:
            return False
        incoming: array.array[int] = array.array("h")
        incoming.frombytes(chunk.pcm16)
        self._samples.extend(incoming)
        overflow = len(self._samples) - self.window_samples
        if overflow > 0:
            del self._samples[:overflow]
        return True

    def snapshot(self) -> bytes:
        return self._samples.tobytes()

    def __len__(self) -> int:
        return len(self._samples)
