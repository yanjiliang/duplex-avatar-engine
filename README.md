# duplex-avatar-engine

[English](README.md) | [中文](README.zh-CN.md)

Model-agnostic streaming runtime for full-duplex digital avatars. The kernel owns the clock, the listen / think / speak / interrupt state machine, and epoch-based barge-in. Lip-sync models and network transports are adapters around that kernel.

This is not another lip-sync model.

## Current status (v0.1)

This repository is a v0.1 foundation: a deterministic kernel, offline scenario playback, tests, and one stub driver.

Included:

- Session kernel with states `IDLE`, `LISTENING`, `THINKING`, `SPEAKING`, `INTERRUPTING`
- Monotonic epoch. Barge-in increments it and drops in-flight audio and frames from the old epoch
- Deterministic audio-master clock (simulated time, not wall time)
- PCM chunker and an epoch-scoped sliding audio window
- Transition mixer with a 150–300 ms interrupt settle (default 200 ms)
- JSON scenario player, including a mid-sentence barge-in fixture
- Metrics: TTFF, interrupt settle, P95 infer time, drop rate, old-epoch leak count
- One deterministic stub `AvatarDriver` (fixed infer delay, RMS debug signal)
- A text report and a small SVG state timeline comparing normal speech with mid-sentence barge-in

Not included:

- A real lip-sync model is not included. MuseTalk is a planned adapter, not part of this repository.
- WebRTC is not included. A WebRTC or WebSocket adapter is planned for a later version.
- No model weights, no GPU inference, and no live media pipeline.

Numbers printed by the scenario player are measurements of this stub on a simulated clock. They are checked against the v0.1 targets below. They are not production latency results.

## Quick start

Requires Python 3.11+. The runtime itself has no third-party dependencies.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

pytest
python -m duplex_avatar play scenarios/barge_in_mid_sentence.json \
  --out reports/barge_in.txt \
  --svg reports/barge_in.svg
python -m duplex_avatar compare --out reports/comparison.txt
```

Run the commands from the repository root. `reports/` is gitignored.

Colab, or any notebook checkout: open [`notebooks/barge_in_mid_sentence.ipynb`](notebooks/barge_in_mid_sentence.ipynb). The first code cell finds this repo (or clones it if you opened the notebook alone) and plays the mid-sentence barge-in scenario. It does not download a model.

Regenerate the tiny WAV fixtures, if you need to:

```bash
python scripts/generate_fixtures.py
```

`reply_a.wav` (2.0 s) and `reply_b.wav` (1.5 s) are mono PCM16 tones with a constant level per 20 ms chunk. They are fixtures, not speech.

## Architecture

Five layers. Detail, the state table, and the epoch timeline are in [docs/architecture.md](docs/architecture.md).

1. **I/O adapter.** Offline JSON scenarios now. WebRTC later, not in this repository.
2. **Kernel.** `DeterministicClock`, `Session`, chunker, sliding window. The session is the only owner of the state and the epoch.
3. **Driver.** `AvatarDriver` protocol. v0.1 implements `StubAvatarDriver` only. A TypeScript sketch of the same contract is in [docs/avatar_driver.ts](docs/avatar_driver.ts). That file is not a shipped runtime.
4. **Mixer.** Idle and listen loops, interrupt settle, audio-master frame grid.
5. **Metrics.** TTFF, settle, P95 infer, drop rate, and the old-epoch leak count.

On barge-in the epoch increases and in-flight audio, driver queue, and frames from the old epoch are discarded. The output gate commits a frame only when its epoch equals the session epoch. The leak count is how many committed frames violate that. It has to stay 0.

## Metric targets

Targets for the runtime, not claimed production results. The bundled scenarios assert the caps that apply to them. A passing run means the stub pipeline on the simulated clock met the cap.

| Metric | Target |
| --- | --- |
| TTFF | < 250 ms |
| Interrupt settle | 150–300 ms |
| P95 infer | < 35 ms (25 fps frame is 40 ms) |
| Drop rate | < 2% |
| Old-epoch leak count | 0 (hard invariant) |

## Roadmap

| Version | What |
| --- | --- |
| v0.1 (this repo) | Kernel, epoch cancel, sliding window, transition mixer, JSON playback, stub driver, normal-speech vs barge-in report |
| v0.2 | A real second model behind `AvatarDriver`, a stabilized driver contract, a one-click Colab notebook and a scoreboard template |
| v0.3 | WebRTC/WebSocket adapter on a dedicated cloud GPU. The kernel stays as it is |

v0.2 and v0.3 are not started.

## Tests

```bash
pytest
```

CI runs the same command, then plays the barge-in scenario and the comparison. The epoch tests show that a driver which keeps emitting the old epoch after `reset` still cannot put those frames into the output, and that the leak count stays 0.

## License

[MIT](LICENSE)
