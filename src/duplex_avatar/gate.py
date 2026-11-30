"""Final output gate for the epoch invariant.

A frame is emitted only when its epoch equals the session epoch at commit
time. Mismatches are counted as drops and are not appended. The leak count
is derived from what was actually committed, so it stays 0 unless a frame
with the wrong epoch is emitted.
"""

from __future__ import annotations

from duplex_avatar.types import VideoFrame


class EpochGate:
    def __init__(self) -> None:
        self.old_epoch_frames_dropped = 0
        self._committed: list[tuple[VideoFrame, int]] = []

    def drop_if_stale(self, frame: VideoFrame, current_epoch: int) -> VideoFrame | None:
        """Reject a driver frame that does not belong to `current_epoch`.

        This does not emit the frame. It only records the drop.
        """
        if frame.epoch != current_epoch:
            self.old_epoch_frames_dropped += 1
            return None
        return frame

    def commit(self, frame: VideoFrame, current_epoch: int) -> VideoFrame | None:
        """Emit `frame` or drop it. Dropped frames are not committed."""
        if frame.epoch != current_epoch:
            self.old_epoch_frames_dropped += 1
            return None
        self._committed.append((frame, current_epoch))
        return frame

    @property
    def old_epoch_leak_count(self) -> int:
        """Committed frames whose epoch is not the session epoch at emit time."""
        return sum(frame.epoch != epoch for frame, epoch in self._committed)

    @property
    def committed(self) -> list[VideoFrame]:
        return [frame for frame, _ in self._committed]
