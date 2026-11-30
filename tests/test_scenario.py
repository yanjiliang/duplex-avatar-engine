"""Offline scenario playback. No GPU and no network."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from duplex_avatar.metrics import RunMetrics
from duplex_avatar.report import render_comparison, render_text_report, render_timeline_svg
from duplex_avatar.scenario import load_scenario, play_scenario

ROOT = Path(__file__).resolve().parents[1]

_BARGE = ROOT / "scenarios" / "barge_in_mid_sentence.json"
_NORMAL = ROOT / "scenarios" / "normal_speech.json"


def _epoch_at(result, pts_ms: int) -> int:
    epoch = 0
    for record in result.transitions:
        if record.pts_ms <= pts_ms:
            epoch = record.epoch
        else:
            break
    return epoch


def test_barge_in_fixture_matches_the_published_timeline() -> None:
    raw = json.loads(_BARGE.read_text(encoding="utf-8"))
    assert raw["name"] == "barge_in_mid_sentence"
    assert raw["fps"] == 25
    assert raw["chunkMs"] == 20
    assert [(event["atMs"], event["event"]) for event in raw["timeline"]] == [
        (0, "state"),
        (1200, "agent_audio"),
        (2850, "barge_in"),
        (3200, "state"),
        (4500, "agent_audio"),
    ]
    assert raw["timeline"][2]["newEpoch"] == 2
    assert raw["timeline"][4]["epoch"] == 3
    assert raw["assertions"]["maxTtffMs"] == 250
    assert raw["assertions"]["maxInterruptSettleMs"] == 300
    assert raw["assertions"]["maxDropRate"] == 0.02


def test_barge_in_scenario_meets_targets_and_drops_the_old_epoch() -> None:
    result = play_scenario(load_scenario(_BARGE))
    assert result.passed, result.failures
    assert result.ttff_ms == 40
    assert [turn.ttff_ms for turn in result.turns] == [40, 20]
    assert result.interrupt_settle_ms == 200
    assert 150 <= result.interrupt_settle_ms <= 300
    assert result.drop_rate == 0.0
    assert result.frames_expected > 0
    assert result.frames_dropped == 0
    assert result.p95_infer_ms == pytest.approx(8.0)
    assert result.old_epoch_leak_count == 0
    # The stub does not offer stale frames; the tail of reply_a is still cancelled.
    assert result.old_epoch_frames_dropped == 0
    bytes_per_chunk = 16000 * 20 // 1000 * 2
    cancelled_chunks = sum(1 for pts in range(1200, 3200, 20) if pts >= 2850)
    assert result.cancelled_audio_bytes == cancelled_chunks * bytes_per_chunk
    assert result.ring_epoch == 3
    assert result.ring_samples == 16000 * 400 // 1000

    for frame in result.frames:
        assert frame.epoch == _epoch_at(result, frame.pts_ms)

    speech_epoch_1 = [frame for frame in result.frames if frame.kind == "speech" and frame.epoch == 1]
    assert speech_epoch_1
    assert speech_epoch_1[0].pts_ms == 1240
    assert speech_epoch_1[0].energy == pytest.approx(160 / 32768)
    assert all(frame.pts_ms < 2850 for frame in speech_epoch_1)
    assert not any(frame.kind == "speech" and frame.epoch == 2 for frame in result.frames)
    speech_epoch_3 = [frame for frame in result.frames if frame.kind == "speech" and frame.epoch == 3]
    assert speech_epoch_3
    assert all(frame.pts_ms >= 4500 for frame in speech_epoch_3)
    assert any(frame.kind == "interrupt" and frame.epoch == 2 for frame in result.frames)

    at_2000 = next(frame for frame in result.frames if frame.pts_ms == 2000)
    assert at_2000.kind == "speech" and at_2000.epoch == 1
    # Chunk at 1980 ms is index 39 of reply_a, sample value 40 * 80.
    assert at_2000.energy == pytest.approx(3200 / 32768)


def test_playback_is_deterministic() -> None:
    first = play_scenario(load_scenario(_BARGE))
    second = play_scenario(load_scenario(_BARGE))
    signature = [
        (frame.pts_ms, frame.epoch, frame.kind, frame.energy) for frame in first.frames
    ]
    assert signature == [
        (frame.pts_ms, frame.epoch, frame.kind, frame.energy) for frame in second.frames
    ]


def test_normal_speech_has_no_cancelled_audio() -> None:
    result = play_scenario(load_scenario(_NORMAL))
    assert result.passed, result.failures
    assert result.ttff_ms == 40
    assert result.interrupt_settle_ms is None
    assert result.cancelled_audio_bytes == 0
    assert result.old_epoch_leak_count == 0
    assert result.drop_rate == 0.0
    assert [turn.epoch for turn in result.turns] == [1]


def test_reports_describe_the_stub_and_not_a_model() -> None:
    barge = play_scenario(load_scenario(_BARGE))
    normal = play_scenario(load_scenario(_NORMAL))
    text = render_text_report(barge)
    comparison = render_comparison([normal, barge])
    svg = render_timeline_svg(barge)
    assert "old_epoch_leak_count: 0" in text
    assert "deterministic stub" in text
    assert "not a lip-sync" in text
    assert "normal_speech" in comparison
    assert "barge_in_mid_sentence" in comparison
    assert "no lip-sync model" in comparison
    assert svg.startswith("<svg")
    assert "barge-in epoch 2" in svg
    assert "not a rendered video" in svg


def test_module_entry_plays_barge_in_without_gpu(tmp_path) -> None:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src")
    report = tmp_path / "report.txt"
    svg = tmp_path / "timeline.svg"
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "duplex_avatar",
            "play",
            str(_BARGE),
            "--out",
            str(report),
            "--svg",
            str(svg),
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    written = report.read_text(encoding="utf-8")
    assert "result: PASS" in written
    assert "old_epoch_leak_count: 0" in written
    assert "deterministic stub" in written
    assert svg.read_text(encoding="utf-8").startswith("<svg")


def test_p95_uses_nearest_rank() -> None:
    metrics = RunMetrics()
    metrics.infer_times_ms = [float(value) for value in range(1, 101)]
    assert metrics.p95_infer_ms == pytest.approx(95.0)
    assert RunMetrics().p95_infer_ms is None
    assert RunMetrics().drop_rate == 0.0
