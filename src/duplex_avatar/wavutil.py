"""Minimal WAV helpers. Mono PCM16 only, stdlib `wave`, no decoder dependency."""

from __future__ import annotations

import array
import math
import wave
from pathlib import Path


def read_wav_pcm16(path: Path) -> tuple[bytes, int]:
    with wave.open(str(path), "rb") as handle:
        channels = handle.getnchannels()
        width = handle.getsampwidth()
        rate = handle.getframerate()
        if channels != 1 or width != 2:
            raise ValueError(f"{path} must be mono 16-bit PCM, got {channels}ch/{width * 8}bit")
        return handle.readframes(handle.getnframes()), rate


def write_stepped_pcm16(
    path: Path,
    *,
    duration_ms: int,
    sample_rate: int,
    chunk_ms: int,
    step: int,
) -> None:
    """Write a deterministic stepped tone.

    Chunk `i` is a constant sample value `(i + 1) * step`. Tests recover the
    chunk index from RMS. This is a fixture signal, not speech.
    """
    if duration_ms % chunk_ms != 0:
        raise ValueError("duration_ms must be a multiple of chunk_ms")
    samples_per_chunk = sample_rate * chunk_ms // 1000
    n_chunks = duration_ms // chunk_ms
    samples: array.array[int] = array.array("h")
    for index in range(n_chunks):
        value = (index + 1) * step
        if not -32768 <= value <= 32767:
            raise ValueError(f"stepped sample {value} does not fit int16")
        samples.extend([value] * samples_per_chunk)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(samples.tobytes())


def pcm_rms(pcm16: bytes) -> float:
    """RMS of little-endian PCM16, scaled to [0, 1]."""
    if len(pcm16) < 2:
        return 0.0
    samples: array.array[int] = array.array("h")
    samples.frombytes(pcm16)
    if samples.itemsize != 2:
        raise ValueError("expected 16-bit samples")
    # `array` uses native endian. WAV is little-endian.
    if _native_is_big_endian():
        samples.byteswap()
    total = 0
    for sample in samples:
        total += sample * sample
    return math.sqrt(total / len(samples)) / 32768.0


def _native_is_big_endian() -> bool:
    return array.array("h", [1]).tobytes()[0] == 0
