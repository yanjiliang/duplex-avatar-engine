"""Regenerate the short stepped-tone WAV fixtures.

The files are deterministic and already committed. Re-run from the repo root:

    python scripts/generate_fixtures.py

They are not speech and not a lip-sync corpus. Each 20 ms chunk is a constant
PCM16 level so tests can tell which chunk a stub frame sampled.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from duplex_avatar.wavutil import write_stepped_pcm16  # noqa: E402


def main() -> None:
    scenarios = ROOT / "scenarios"
    write_stepped_pcm16(
        scenarios / "reply_a.wav",
        duration_ms=2000,
        sample_rate=16000,
        chunk_ms=20,
        step=80,
    )
    write_stepped_pcm16(
        scenarios / "reply_b.wav",
        duration_ms=1500,
        sample_rate=16000,
        chunk_ms=20,
        step=60,
    )
    print(f"wrote {scenarios / 'reply_a.wav'}")
    print(f"wrote {scenarios / 'reply_b.wav'}")


if __name__ == "__main__":
    main()
