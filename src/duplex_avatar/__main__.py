"""Offline scenario player.

    python -m duplex_avatar play scenarios/barge_in_mid_sentence.json
    python -m duplex_avatar compare

Run from the repository root so scenario paths resolve. This entry does not
start a server, open a WebRTC peer, or load a model.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from duplex_avatar.report import render_comparison, render_text_report, render_timeline_svg
from duplex_avatar.scenario import load_scenario, play_scenario

_NORMAL = Path("scenarios/normal_speech.json")
_BARGE = Path("scenarios/barge_in_mid_sentence.json")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="duplex_avatar",
        description="Offline full-duplex avatar runtime (v0.1 deterministic stub).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    play = sub.add_parser("play", help="Play one JSON scenario and write a report")
    play.add_argument("scenario", type=Path)
    play.add_argument("--out", type=Path, help="Write the text report to this path")
    play.add_argument("--svg", type=Path, help="Write an annotated timeline SVG")

    compare = sub.add_parser(
        "compare",
        help="Compare scenarios/normal_speech.json with scenarios/barge_in_mid_sentence.json",
    )
    compare.add_argument("--out", type=Path, help="Write the comparison report to this path")
    compare.add_argument(
        "--svg-dir",
        type=Path,
        help="Write one timeline SVG per scenario into this directory",
    )

    args = parser.parse_args(argv)
    if args.command == "play":
        result = play_scenario(load_scenario(args.scenario))
        text = render_text_report(result)
        _emit_text(text, args.out)
        if args.svg is not None:
            _write(args.svg, render_timeline_svg(result))
        return 0 if result.passed else 1
    if args.command == "compare":
        results = [
            play_scenario(load_scenario(_NORMAL)),
            play_scenario(load_scenario(_BARGE)),
        ]
        text = render_comparison(results)
        _emit_text(text, args.out)
        if args.svg_dir is not None:
            args.svg_dir.mkdir(parents=True, exist_ok=True)
            for result in results:
                _write(args.svg_dir / f"{result.scenario.name}.svg", render_timeline_svg(result))
        return 0 if all(result.passed for result in results) else 1
    parser.error(f"unknown command {args.command}")
    return 2


def _emit_text(text: str, path: Path | None) -> None:
    sys.stdout.write(text)
    if path is not None:
        _write(path, text)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
