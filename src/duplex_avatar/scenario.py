"""JSON scenario loader and offline player.

Playback is a discrete-event simulation on `DeterministicClock`. It reads
local WAV fixtures and does not use the network or a GPU.
"""

from __future__ import annotations

import heapq
import json
from dataclasses import dataclass, field
from pathlib import Path

from duplex_avatar.metrics import TurnRecord
from duplex_avatar.runtime import Runtime
from duplex_avatar.session import SessionState, TransitionRecord
from duplex_avatar.types import VideoFrame
from duplex_avatar.wavutil import read_wav_pcm16

_PRIO_SETTLE = 0
_PRIO_STATE = 1
_PRIO_TURN_START = 2
_PRIO_BARGE = 3
_PRIO_TURN_END = 4
_PRIO_FRAME = 5


@dataclass(frozen=True)
class ScenarioEvent:
    at_ms: int
    event: str
    value: str | None = None
    file: str | None = None
    epoch: int | None = None
    new_epoch: int | None = None


@dataclass(frozen=True)
class ScenarioAssertions:
    max_ttff_ms: int | None = None
    max_interrupt_settle_ms: int | None = None
    max_drop_rate: float | None = None


@dataclass(frozen=True)
class Scenario:
    name: str
    fps: int
    chunk_ms: int
    avatar: str
    timeline: tuple[ScenarioEvent, ...]
    assertions: ScenarioAssertions
    sample_rate: int = 16000
    settle_ms: int = 200
    window_ms: int = 400
    path: Path | None = None


@dataclass
class PlayResult:
    scenario: Scenario
    frames: list[VideoFrame]
    transitions: list[TransitionRecord]
    failures: list[str] = field(default_factory=list)
    ttff_ms: int | None = None
    interrupt_settle_ms: int | None = None
    p95_infer_ms: float | None = None
    drop_rate: float = 0.0
    frames_expected: int = 0
    frames_dropped: int = 0
    old_epoch_frames_dropped: int = 0
    old_epoch_leak_count: int = 0
    cancelled_audio_bytes: int = 0
    ring_epoch: int = 0
    ring_samples: int = 0
    turns: list[TurnRecord] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.failures


def load_scenario(path: Path) -> Scenario:
    raw = json.loads(path.read_text(encoding="utf-8"))
    timeline = tuple(_parse_event(item) for item in raw["timeline"])
    assertions_raw = raw.get("assertions") or {}
    assertions = ScenarioAssertions(
        max_ttff_ms=_optional_int(assertions_raw, "maxTtffMs"),
        max_interrupt_settle_ms=_optional_int(assertions_raw, "maxInterruptSettleMs"),
        max_drop_rate=_optional_float(assertions_raw, "maxDropRate"),
    )
    return Scenario(
        name=str(raw["name"]),
        fps=int(raw["fps"]),
        chunk_ms=int(raw["chunkMs"]),
        avatar=str(raw["avatar"]),
        timeline=timeline,
        assertions=assertions,
        sample_rate=int(raw.get("sampleRate", 16000)),
        settle_ms=int(raw.get("settleMs", 200)),
        window_ms=int(raw.get("windowMs", 400)),
        path=path,
    )


def play_scenario(scenario: Scenario, *, audio_dir: Path | None = None) -> PlayResult:
    root = audio_dir
    if root is None:
        if scenario.path is None:
            raise ValueError("audio_dir is required when the scenario has no path")
        root = scenario.path.parent
    runtime = Runtime(
        fps=scenario.fps,
        chunk_ms=scenario.chunk_ms,
        sample_rate=scenario.sample_rate,
        settle_ms=scenario.settle_ms,
        window_ms=scenario.window_ms,
    )
    runtime.warmup({"avatar": scenario.avatar, "driver": "stub"})
    _run_timeline(runtime, scenario, root)
    return _result_from_runtime(scenario, runtime)


def evaluate(result: PlayResult) -> list[str]:
    """Check scenario assertions plus the hard leak invariant."""
    failures: list[str] = []
    assertions = result.scenario.assertions
    if result.old_epoch_leak_count != 0:
        failures.append(f"old_epoch_leak_count {result.old_epoch_leak_count} != 0")
    if assertions.max_ttff_ms is not None:
        if result.ttff_ms is None:
            failures.append("ttff_ms was not measured")
        elif result.ttff_ms > assertions.max_ttff_ms:
            failures.append(f"ttff_ms {result.ttff_ms} > {assertions.max_ttff_ms}")
    if assertions.max_interrupt_settle_ms is not None:
        if result.interrupt_settle_ms is None:
            failures.append("interrupt_settle_ms was not measured")
        elif result.interrupt_settle_ms > assertions.max_interrupt_settle_ms:
            failures.append(
                f"interrupt_settle_ms {result.interrupt_settle_ms} > "
                f"{assertions.max_interrupt_settle_ms}"
            )
    if assertions.max_drop_rate is not None and result.drop_rate > assertions.max_drop_rate:
        failures.append(f"drop_rate {result.drop_rate:.4f} > {assertions.max_drop_rate}")
    return failures


def _run_timeline(runtime: Runtime, scenario: Scenario, audio_dir: Path) -> None:
    heap: list[tuple[int, int, int, str, object]] = []
    seq = 0

    def schedule(at_ms: int, priority: int, kind: str, payload: object) -> None:
        nonlocal seq
        heapq.heappush(heap, (at_ms, priority, seq, kind, payload))
        seq += 1

    horizon = 0
    for event in scenario.timeline:
        horizon = max(horizon, event.at_ms)
        if event.event == "state":
            schedule(event.at_ms, _PRIO_STATE, "state", event.value)
        elif event.event == "agent_audio":
            schedule(event.at_ms, _PRIO_TURN_START, "agent_audio", event)
            duration = _wav_duration_ms(audio_dir / str(event.file), scenario.sample_rate)
            horizon = max(horizon, event.at_ms + duration)
        elif event.event == "barge_in":
            schedule(event.at_ms, _PRIO_BARGE, "barge_in", event.new_epoch)
        elif event.event == "agent_turn_end":
            schedule(event.at_ms, _PRIO_TURN_END, "agent_turn_end", None)
        else:
            raise ValueError(f"unknown scenario event {event.event}")

    frame_interval = runtime.mixer.frame_interval_ms
    frame_pts = 0
    last_frame = horizon + frame_interval
    while frame_pts <= last_frame:
        schedule(frame_pts, _PRIO_FRAME, "frame", frame_pts)
        frame_pts += frame_interval

    while heap:
        at_ms, _priority, _seq, kind, payload = heapq.heappop(heap)
        if kind == "state":
            _apply_state(runtime, str(payload), at_ms)
        elif kind == "agent_audio":
            assert isinstance(payload, ScenarioEvent)
            _start_audio(runtime, payload, at_ms, audio_dir, scenario.sample_rate)
        elif kind == "barge_in":
            new_epoch = None if payload is None else int(payload)
            runtime.barge_in(at_ms, new_epoch=new_epoch)
            schedule(at_ms + runtime.mixer.settle_ms, _PRIO_SETTLE, "settle", None)
        elif kind == "settle":
            runtime.advance_to(at_ms)
        elif kind == "agent_turn_end":
            runtime.end_agent_turn(at_ms)
        elif kind == "frame":
            runtime.present(int(payload))
        else:
            raise ValueError(f"unknown scheduled kind {kind}")


def _apply_state(runtime: Runtime, value: str, pts_ms: int) -> None:
    target = SessionState(value)
    if runtime.session.state == target:
        runtime.advance_to(pts_ms)
        return
    if target == SessionState.LISTENING and runtime.session.state == SessionState.IDLE:
        runtime.user_speech_start(pts_ms)
        return
    if (
        target == SessionState.LISTENING
        and runtime.session.state == SessionState.INTERRUPTING
    ):
        runtime.advance_to(pts_ms)
        if runtime.session.state != SessionState.LISTENING:
            raise ValueError("scenario requested LISTENING before interrupt settle elapsed")
        return
    raise ValueError(f"scenario cannot move {runtime.session.state.value} to {target.value}")


def _start_audio(
    runtime: Runtime,
    event: ScenarioEvent,
    pts_ms: int,
    audio_dir: Path,
    sample_rate: int,
) -> None:
    if event.file is None or event.epoch is None:
        raise ValueError("agent_audio requires file and epoch")
    pcm, rate = read_wav_pcm16(audio_dir / event.file)
    if rate != sample_rate:
        raise ValueError(f"{event.file} sample rate {rate} != scenario {sample_rate}")
    runtime.begin_agent_turn(pts_ms, epoch=event.epoch)
    runtime.push_pcm(pcm, epoch=event.epoch, pts_ms=pts_ms)
    runtime.flush_audio()


def _wav_duration_ms(path: Path, sample_rate: int) -> int:
    pcm, rate = read_wav_pcm16(path)
    if rate != sample_rate:
        raise ValueError(f"{path} sample rate {rate} != scenario {sample_rate}")
    return (len(pcm) // 2) * 1000 // rate


def _result_from_runtime(scenario: Scenario, runtime: Runtime) -> PlayResult:
    metrics = runtime.metrics
    result = PlayResult(
        scenario=scenario,
        frames=list(runtime.frames),
        transitions=list(runtime.session.history),
        ttff_ms=metrics.ttff_ms,
        interrupt_settle_ms=metrics.interrupt_settle_ms,
        p95_infer_ms=metrics.p95_infer_ms,
        drop_rate=metrics.drop_rate,
        frames_expected=metrics.frames_expected,
        frames_dropped=metrics.frames_dropped,
        old_epoch_frames_dropped=metrics.old_epoch_frames_dropped,
        old_epoch_leak_count=metrics.old_epoch_leak_count,
        cancelled_audio_bytes=metrics.cancelled_audio_bytes,
        ring_epoch=runtime.ring.epoch,
        ring_samples=len(runtime.ring),
        turns=list(metrics.turns),
    )
    result.failures = evaluate(result)
    return result


def _parse_event(item: dict[str, object]) -> ScenarioEvent:
    epoch = item.get("epoch")
    new_epoch = item.get("newEpoch")
    value = item.get("value")
    file_name = item.get("file")
    return ScenarioEvent(
        at_ms=int(item["atMs"]),
        event=str(item["event"]),
        value=None if value is None else str(value),
        file=None if file_name is None else str(file_name),
        epoch=None if epoch is None else int(epoch),
        new_epoch=None if new_epoch is None else int(new_epoch),
    )


def _optional_int(raw: dict[str, object], key: str) -> int | None:
    if key not in raw or raw[key] is None:
        return None
    return int(raw[key])


def _optional_float(raw: dict[str, object], key: str) -> float | None:
    if key not in raw or raw[key] is None:
        return None
    return float(raw[key])
