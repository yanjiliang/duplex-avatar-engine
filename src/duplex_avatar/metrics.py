"""Run metrics.

v0.1 records these on the simulated clock against the stub driver. They are
pipeline measurements, not wall-clock production results. Targets live with
the scenario assertions and in the docs; this module only computes values.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field


@dataclass
class TurnRecord:
    epoch: int
    started_pts: int
    first_speech_pts: int | None = None

    @property
    def ttff_ms(self) -> int | None:
        if self.first_speech_pts is None:
            return None
        return self.first_speech_pts - self.started_pts


@dataclass
class RunMetrics:
    turns: list[TurnRecord] = field(default_factory=list)
    infer_times_ms: list[float] = field(default_factory=list)
    frames_expected: int = 0
    frames_dropped: int = 0
    frames_emitted: int = 0
    old_epoch_frames_dropped: int = 0
    old_epoch_leak_count: int = 0
    cancelled_audio_bytes: int = 0
    interrupt_started_pts: int | None = None
    interrupt_settle_ms: int | None = None

    def start_turn(self, epoch: int, pts_ms: int) -> None:
        self.turns.append(TurnRecord(epoch=epoch, started_pts=pts_ms))

    def note_speech_frame(self, epoch: int, pts_ms: int) -> None:
        for turn in self.turns:
            if turn.epoch == epoch and turn.first_speech_pts is None:
                turn.first_speech_pts = pts_ms
                return

    @property
    def ttff_ms(self) -> int | None:
        """Worst time-to-first-speech-frame across turns in this run."""
        values = [turn.ttff_ms for turn in self.turns if turn.ttff_ms is not None]
        if not values:
            return None
        return max(values)

    @property
    def drop_rate(self) -> float:
        if self.frames_expected == 0:
            return 0.0
        return self.frames_dropped / self.frames_expected

    @property
    def p95_infer_ms(self) -> float | None:
        if not self.infer_times_ms:
            return None
        ordered = sorted(self.infer_times_ms)
        index = max(0, math.ceil(0.95 * len(ordered)) - 1)
        return float(ordered[index])
