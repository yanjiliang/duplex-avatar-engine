# Architecture

`duplex-avatar-engine` is a streaming **drive and listen/speak/interrupt** runtime for full-duplex digital avatars. It is model-agnostic on purpose: the kernel owns the clock, the session, and epoch barge-in. Lip-sync models and network transports are adapters. v0.1 ships the kernel, an offline JSON player, metrics, and one deterministic stub driver.

A real lip-sync model is not included. WebRTC is not included.

## Ownership

Each piece of state has one owner.

| State | Owner |
| --- | --- |
| Audio-master time (`pts_ms`) | `DeterministicClock` |
| Session state and the monotonic epoch | `Session` |
| Unflushed PCM tail | `AudioChunker` |
| Sliding audio window | `AudioRingBuffer` |
| In-flight chunk queue | `AvatarDriver` |
| Presented frames | `EpochGate` |

Nothing else writes those. On barge-in the session epoch increases, and every other owner drops work that belongs to the previous epoch. Old work is not drained.

## Five layers

### 1. I/O adapter

v0.1's only adapter is the offline JSON scenario player (`duplex_avatar.scenario`). It reads a timeline and local WAV fixtures and steps a simulated clock. It does not open a socket.

WebRTC and WebSocket adapters are a later layer. They are expected to feed the same control events and PCM into the kernel. They are not implemented.

### 2. Clock and session kernel

`DeterministicClock` is monotonic and does not read wall time. Scenario playback and tests see the same `pts_ms` every run.

`Session` is the only object that changes `SessionState` or the epoch. The epoch starts at 0, meaning "no agent generation yet". `agent_turn_start` and `barge_in` move it to a strictly greater integer. A requested epoch that is less than or equal to the current one is an error.

`AudioChunker` slices PCM16 into `chunk_ms` blocks and stamps each block with the epoch that owns it. A partial tail is dropped on `reset`, not attached to the next epoch.

`AudioRingBuffer` keeps at most `window_ms` (default 400 ms) of the **current** epoch. Writes from any other epoch are ignored. `reset` clears the window before the new epoch can read it.

### 3. Model driver

`AvatarDriver` is a Python `Protocol`:

| Method | Contract |
| --- | --- |
| `warmup(config)` | Prepare the adapter. The stub stores the config and loads no weights. |
| `push_audio(chunk)` | Enqueue one `AudioChunk`. The chunk carries `epoch`, `seq`, `pts_ms`, `sample_rate`, and `pcm16`. |
| `pull_frame(pts_ms, epoch)` | Return the frame for that epoch at that presentation time, or `None` if it is not ready. |
| `reset(new_epoch, now_ms=0)` | Abort in-flight work, clear the queue, adopt `new_epoch`. Return PCM bytes whose chunks had not started (`pts_ms >= now_ms`). |

The same shape is sketched in [`avatar_driver.ts`](avatar_driver.ts) for a future non-Python adapter. That file is not a second runtime and is not built.

v0.1's only implementation is `StubAvatarDriver`. It samples the RMS of the latest ready chunk and waits a fixed `infer_ms` (default 8) on the simulated clock. The `energy` field is that RMS in `[0, 1]`. It is a pipeline debug signal, not a viseme and not lip-sync. The stub refuses `push_audio` whose epoch is not the driver's current epoch.

### 4. Transition mixer and A/V pacer

The audio clock is the master. Video does not advance time. The player asks for one frame per grid point of `1000 / fps` milliseconds. v0.1 requires `fps` to divide 1000 so the grid stays on integers (25 fps → 40 ms).

`TransitionMixer` emits:

| Session state | Frame |
| --- | --- |
| `IDLE` | Idle loop |
| `LISTENING`, `THINKING` | Listen loop |
| `SPEAKING`, speech frame ready for this epoch | That speech frame |
| `SPEAKING`, speech frame not ready yet | Listen loop (pipeline hold, not a drop) |
| `INTERRUPTING` | Interrupt loop, stamped with the **new** epoch |

Interrupt settle is configured in the closed range **150–300 ms** (default 200). The session stays in `INTERRUPTING` until the simulated clock has moved at least `settle_ms` past the barge-in, then `complete_interrupt` moves it to `LISTENING` without changing the epoch.

Pacing drops are speech frames that were expected (the turn is open, the pipeline delay has elapsed, and audio covers that `pts_ms`) but the driver returned nothing. Epoch cancels are not pacing drops. They are counted separately.

### 5. Observability

A run records:

| Metric | Meaning in v0.1 |
| --- | --- |
| TTFF | Simulated milliseconds from `agent_turn_start` to the first **speech** frame of that epoch. The run-level figure is the worst turn. |
| Interrupt settle | Simulated milliseconds from `barge_in` until the session leaves `INTERRUPTING`. |
| P95 infer | Nearest-rank 95th percentile of the stub's per-speech-frame `infer_ms` samples. |
| Drop rate | Pacing drops / expected speech frames. |
| Cancelled audio bytes | PCM whose chunk start is at or after the barge-in, plus any unflushed tail. |
| Old-epoch frames dropped | Frames offered to the output path with the wrong epoch and rejected. |
| Old-epoch leak count | Committed frames whose epoch is not the session epoch at commit time. |

The leak count is derived from committed output, not from a counter that is incremented beside a separate append. It is 0 unless a wrong-epoch frame was actually emitted.

These are stub-pipeline numbers on a simulated clock. They are not wall-clock measurements and not results from a lip-sync model.

## State table

| From | Event | To | Epoch |
| --- | --- | --- | --- |
| `IDLE` | `user_speech_start` | `LISTENING` | unchanged |
| `LISTENING` | `user_speech_start` | `LISTENING` | unchanged (idempotent) |
| `LISTENING` | `user_speech_end` | `THINKING` | unchanged |
| `LISTENING` | `agent_turn_start` | `SPEAKING` | increases |
| `THINKING` | `agent_turn_start` | `SPEAKING` | increases |
| `SPEAKING` | `barge_in` | `INTERRUPTING` | increases |
| `THINKING` | `barge_in` | `INTERRUPTING` | increases |
| `SPEAKING` | `agent_turn_end` | `IDLE` | unchanged |
| `INTERRUPTING` | settle elapsed | `LISTENING` | unchanged |

Any other control event in a given state raises `SessionTransitionError`. Settle is not a control event; the mixer clock calls `Session.complete_interrupt`.

```mermaid
stateDiagram-v2
  [*] --> IDLE
  IDLE --> LISTENING: user_speech_start
  LISTENING --> THINKING: user_speech_end
  LISTENING --> SPEAKING: agent_turn_start
  THINKING --> SPEAKING: agent_turn_start
  SPEAKING --> INTERRUPTING: barge_in
  THINKING --> INTERRUPTING: barge_in
  INTERRUPTING --> LISTENING: settle elapsed
  SPEAKING --> IDLE: agent_turn_end
```

## Epoch sequence

Bundled scenario `scenarios/barge_in_mid_sentence.json`. The stub's infer delay is 8 ms and the frame grid is 40 ms, so the first speech frame of a turn is the first grid point at or after `start + 8`.

| pts (ms) | What happens | State after | Epoch |
| --- | --- | --- | --- |
| 0 | Scenario sets `LISTENING` (`user_speech_start`) | `LISTENING` | 0 |
| 1200 | `reply_a.wav` starts as agent epoch 1. The whole utterance is queued. | `SPEAKING` | 1 |
| 1240 | First speech frame of epoch 1. TTFF on the simulated clock is 40 ms. | `SPEAKING` | 1 |
| 2850 | `barge_in` with `newEpoch` 2. The driver queue and the audio window are cleared. Chunks whose start is ≥ 2850 are cancelled audio. | `INTERRUPTING` | 2 |
| 2880–3040 | Interrupt-loop frames, epoch 2. No epoch-1 speech frame is committed. | `INTERRUPTING` | 2 |
| 3050 | 200 ms settle elapses. | `LISTENING` | 2 |
| 3200 | Scenario sets `LISTENING` again. Already listening, so this is a no-op. | `LISTENING` | 2 |
| 4500 | `reply_b.wav` starts as agent epoch 3. | `SPEAKING` | 3 |
| 4520 | First speech frame of epoch 3. TTFF for this turn is 20 ms. | `SPEAKING` | 3 |

Epoch 2 is the post-interrupt generation (the user has the floor). It is not an agent utterance. The next agent utterance must take a newer epoch, here 3.

`scenarios/normal_speech.json` is the comparison case: one agent turn, no barge-in, no cancelled audio.

## Output invariant

`EpochGate` is the last step before a frame is part of the run.

1. A driver frame whose `epoch` is not the session epoch is dropped and counted. It is not mixed and not committed.
2. The mixer builds the frame for the current state and stamps loop frames with the current epoch.
3. `commit` appends a frame only when its epoch equals the session epoch. A mismatch is a drop, not an emit.
4. `old_epoch_leak_count` is the number of **committed** frames that fail that equality. The hard invariant is 0.

A driver that ignores `reset` and keeps returning old frames is still safe: those frames are dropped and the leak count stays 0. `tests/test_epoch_drop.py` builds that driver on purpose. The stub itself also clears its queue and will not return an old epoch after `reset`.

## Metric targets

These are engineering targets for the runtime. v0.1 does not claim them as production results. The scenario files encode the numeric caps the offline player checks. A passing stub run means the **simulated** pipeline met the cap, which a zero-weight stub is expected to do.

| Metric | Target |
| --- | --- |
| TTFF | < 250 ms |
| Interrupt settle | 150–300 ms |
| P95 infer | < 35 ms, so a 25 fps tick (40 ms) can hold |
| Drop rate | < 2% |
| Old-epoch leak count | 0, hard invariant |

## Audio fixtures

`reply_a.wav` is 2.0 s and `reply_b.wav` is 1.5 s, mono PCM16 at 16 kHz. Each 20 ms chunk is a constant sample, so the stub's `energy` identifies the chunk. They are generated by `scripts/generate_fixtures.py`. They are not speech recordings and they are small on purpose.

`reply_a.wav` starts at 1200 ms in the barge-in scenario and runs to 3200 ms, so the barge-in at 2850 ms lands in the middle of queued audio.

## Roadmap (not implemented)

| Version | Scope |
| --- | --- |
| v0.1 (this repository) | Kernel, epoch cancel, sliding audio window, transition mixer, JSON scenario playback, one stub driver, text and SVG comparison of normal speech vs mid-sentence barge-in. |
| v0.2 | A second, real model behind `AvatarDriver`; stabilize that protocol against the real adapter; a one-click Colab notebook and a scoreboard template. |
| v0.3 | WebRTC/WebSocket adapter on a dedicated cloud GPU. The kernel stays the clock, the state machine, and the epoch. |

## What is intentionally absent

- No neural lip-sync (MuseTalk or otherwise), no weights, no CUDA.
- No WebRTC, WebSocket, or signaling server.
- No rendered talking-head video. The SVG timeline is a state diagram, not a frame sequence from a model.
