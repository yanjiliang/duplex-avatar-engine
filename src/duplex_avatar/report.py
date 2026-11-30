"""Text and SVG reports for offline scenario runs.

The SVG is a state timeline, not a rendered avatar. v0.1 does not generate
video.
"""

from __future__ import annotations

from duplex_avatar.scenario import PlayResult
from duplex_avatar.types import SessionState

_STATE_COLOR = {
    SessionState.IDLE: "#e5e7eb",
    SessionState.LISTENING: "#bfdbfe",
    SessionState.THINKING: "#fde68a",
    SessionState.SPEAKING: "#bbf7d0",
    SessionState.INTERRUPTING: "#fecaca",
}


def render_text_report(result: PlayResult) -> str:
    lines = _header()
    lines.append(f"scenario: {result.scenario.name}")
    lines.append(f"avatar: {result.scenario.avatar}")
    lines.append(f"fps: {result.scenario.fps}")
    lines.append(f"chunk_ms: {result.scenario.chunk_ms}")
    lines.append("")
    lines.extend(_metric_lines(result))
    lines.append("")
    lines.append("targets:")
    lines.extend(_target_lines(result))
    lines.append("")
    lines.append(f"result: {'PASS' if result.passed else 'FAIL'}")
    if result.failures:
        for failure in result.failures:
            lines.append(f"  - {failure}")
    lines.append("")
    return "\n".join(lines)


def render_comparison(results: list[PlayResult]) -> str:
    lines = _header()
    lines.append("comparison: normal speech vs mid-sentence barge-in")
    lines.append("")
    header = (
        f"{'scenario':<28} {'ttff_ms':>8} {'settle_ms':>10} {'p95_infer_ms':>13} "
        f"{'drop_rate':>10} {'cancelled_bytes':>16} {'leak':>6}"
    )
    lines.append(header)
    for result in results:
        settle = "—" if result.interrupt_settle_ms is None else str(result.interrupt_settle_ms)
        ttff = "—" if result.ttff_ms is None else str(result.ttff_ms)
        p95 = "—" if result.p95_infer_ms is None else f"{result.p95_infer_ms:.1f}"
        lines.append(
            f"{result.scenario.name:<28} {ttff:>8} {settle:>10} {p95:>13} "
            f"{result.drop_rate:>10.4f} {result.cancelled_audio_bytes:>16} "
            f"{result.old_epoch_leak_count:>6}"
        )
    lines.append("")
    for result in results:
        status = "PASS" if result.passed else "FAIL"
        lines.append(f"{result.scenario.name} assertions: {status}")
        for failure in result.failures:
            lines.append(f"  - {failure}")
    lines.append("")
    return "\n".join(lines)


def render_timeline_svg(result: PlayResult) -> str:
    """Annotated state timeline. Width is fixed; time is the simulated clock."""
    end_ms = 0
    if result.frames:
        end_ms = max(end_ms, result.frames[-1].pts_ms)
    if result.transitions:
        end_ms = max(end_ms, result.transitions[-1].pts_ms)
    end_ms = max(end_ms, 1)
    width = 760
    height = 168
    left = 16
    right = 16
    top = 36
    bar_h = 36
    plot_w = width - left - right

    def x_of(pts: int) -> float:
        return left + (pts / end_ms) * plot_w

    spans = _state_spans(result, end_ms)
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        f'<text x="{left}" y="22" font-family="sans-serif" font-size="14" fill="#111827">'
        f"{_xml(result.scenario.name)} — stub timeline, not a rendered video</text>",
    ]
    for start, stop, state in spans:
        x = x_of(start)
        w = max(1.0, x_of(stop) - x)
        color = _STATE_COLOR[state]
        parts.append(
            f'<rect x="{x:.2f}" y="{top}" width="{w:.2f}" height="{bar_h}" '
            f'fill="{color}" stroke="#ffffff"/>'
        )
        if w > 48:
            parts.append(
                f'<text x="{x + 4:.2f}" y="{top + 23}" font-family="sans-serif" '
                f'font-size="11" fill="#111827">{state.value}</text>'
            )
    for record in result.transitions:
        if record.event != "barge_in":
            continue
        x = x_of(record.pts_ms)
        parts.append(
            f'<line x1="{x:.2f}" y1="{top - 6}" x2="{x:.2f}" y2="{top + bar_h + 16}" '
            f'stroke="#b91c1c" stroke-width="2"/>'
        )
        parts.append(
            f'<text x="{x + 4:.2f}" y="{top + bar_h + 28}" font-family="sans-serif" '
            f'font-size="11" fill="#b91c1c">barge-in epoch {record.epoch}</text>'
        )
    parts.append(
        f'<text x="{left}" y="{height - 12}" font-family="sans-serif" font-size="11" '
        f'fill="#4b5563">leak {result.old_epoch_leak_count} · '
        f"cancelled audio bytes {result.cancelled_audio_bytes} · "
        f"simulated clock 0–{end_ms} ms</text>"
    )
    parts.append("</svg>")
    return "".join(parts)


def _header() -> list[str]:
    return [
        "duplex-avatar-engine v0.1 offline report",
        "driver: deterministic stub (no lip-sync model)",
        "clock: simulated timeline (not wall clock)",
        "note: figures below are stub-pipeline measurements against v0.1 targets.",
        "They are not production latency results and not a lip-sync benchmark.",
        "",
    ]


def _metric_lines(result: PlayResult) -> list[str]:
    ttff = "—" if result.ttff_ms is None else str(result.ttff_ms)
    settle = "—" if result.interrupt_settle_ms is None else str(result.interrupt_settle_ms)
    p95 = "—" if result.p95_infer_ms is None else f"{result.p95_infer_ms:.1f}"
    lines = [
        f"ttff_ms: {ttff}",
    ]
    for turn in result.turns:
        turn_ttff = "—" if turn.ttff_ms is None else str(turn.ttff_ms)
        lines.append(
            f"  epoch {turn.epoch} started_pts {turn.started_pts} ttff_ms {turn_ttff}"
        )
    lines.extend(
        [
            f"interrupt_settle_ms: {settle}",
            f"p95_infer_ms: {p95}",
            f"drop_rate: {result.drop_rate:.4f}",
            f"frames_expected: {result.frames_expected}",
            f"frames_dropped: {result.frames_dropped}",
            f"old_epoch_frames_dropped: {result.old_epoch_frames_dropped}",
            f"cancelled_audio_bytes: {result.cancelled_audio_bytes}",
            f"old_epoch_leak_count: {result.old_epoch_leak_count}",
        ]
    )
    return lines


def _target_lines(result: PlayResult) -> list[str]:
    assertions = result.scenario.assertions
    lines: list[str] = []
    if assertions.max_ttff_ms is not None:
        lines.append(f"  ttff_ms < {assertions.max_ttff_ms}: {_mark(result, 'ttff')}")
    if assertions.max_interrupt_settle_ms is not None:
        lines.append(
            f"  interrupt_settle_ms <= {assertions.max_interrupt_settle_ms}: "
            f"{_mark(result, 'settle')}"
        )
    if assertions.max_drop_rate is not None:
        lines.append(f"  drop_rate <= {assertions.max_drop_rate}: {_mark(result, 'drop')}")
    lines.append(f"  old_epoch_leak_count == 0: {_mark(result, 'leak')}")
    return lines


def _mark(result: PlayResult, kind: str) -> str:
    text = " ".join(result.failures)
    if kind == "ttff":
        failed = "ttff_ms" in text
    elif kind == "settle":
        failed = "interrupt_settle_ms" in text
    elif kind == "drop":
        failed = "drop_rate" in text
    else:
        failed = "old_epoch_leak_count" in text
    return "fail" if failed else "pass"


def _state_spans(
    result: PlayResult, end_ms: int
) -> list[tuple[int, int, SessionState]]:
    if not result.transitions:
        return [(0, end_ms, SessionState.IDLE)]
    spans: list[tuple[int, int, SessionState]] = []
    first = result.transitions[0]
    if first.pts_ms > 0:
        spans.append((0, first.pts_ms, first.from_state))
    for index, record in enumerate(result.transitions):
        stop = (
            result.transitions[index + 1].pts_ms
            if index + 1 < len(result.transitions)
            else end_ms
        )
        if stop < record.pts_ms:
            stop = record.pts_ms
        spans.append((record.pts_ms, stop, record.to_state))
    return spans


def _xml(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )
