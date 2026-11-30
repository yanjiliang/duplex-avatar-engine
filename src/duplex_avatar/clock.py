"""Audio-master clock.

The v0.1 clock is deterministic and simulated. It does not read wall time.
Presentation timestamps only move forward, which keeps scenario playback and
tests reproducible.
"""

from __future__ import annotations


class ClockError(ValueError):
    """The clock was asked to move backwards."""


class DeterministicClock:
    def __init__(self, start_ms: int = 0) -> None:
        if start_ms < 0:
            raise ValueError("start_ms must be >= 0")
        self._pts_ms = start_ms

    @property
    def pts_ms(self) -> int:
        return self._pts_ms

    def advance(self, delta_ms: int) -> int:
        if delta_ms < 0:
            raise ClockError("clock cannot go backwards")
        self._pts_ms += delta_ms
        return self._pts_ms

    def seek(self, pts_ms: int) -> int:
        if pts_ms < self._pts_ms:
            raise ClockError(f"clock cannot seek backwards ({pts_ms} < {self._pts_ms})")
        self._pts_ms = pts_ms
        return self._pts_ms
