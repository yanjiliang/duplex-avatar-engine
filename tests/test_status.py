"""The published docs must not describe unshipped work as present."""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

_REQUIRED = (
    "A real lip-sync model is not included.",
    "WebRTC is not included.",
    "deterministic stub",
    "v0.1",
)
_REQUIRED_ZH = (
    "本仓库不包含真实的唇形同步模型。",
    "本仓库不包含 WebRTC。",
    "v0.1",
)


def test_readmes_state_what_is_not_shipped() -> None:
    english = (ROOT / "README.md").read_text(encoding="utf-8")
    chinese = (ROOT / "README.zh-CN.md").read_text(encoding="utf-8")
    architecture = (ROOT / "docs" / "architecture.md").read_text(encoding="utf-8")
    for phrase in _REQUIRED:
        assert phrase in english
        assert phrase in architecture
    for phrase in _REQUIRED_ZH:
        assert phrase in chinese
    assert "MuseTalk is a planned adapter, not part of this repository." in english
    assert "production latency results" in english
    assert "生产环境的延迟结果" in chinese


def test_kernel_sources_do_not_import_a_model_or_webrtc() -> None:
    pattern = re.compile(
        r"^\s*(?:import|from)\s+(torch|aiortc|cv2|tensorflow|websockets|musetalk)\b",
        re.MULTILINE,
    )
    root = ROOT / "src" / "duplex_avatar"
    for path in sorted(root.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        assert pattern.search(text) is None, path.name


def test_notebook_plays_the_barge_in_scenario_and_skips_models() -> None:
    notebook = json.loads(
        (ROOT / "notebooks" / "barge_in_mid_sentence.ipynb").read_text(encoding="utf-8")
    )
    sources: list[str] = []
    for cell in notebook["cells"]:
        source = cell["source"]
        if isinstance(source, list):
            sources.append("".join(source))
        else:
            sources.append(str(source))
    text = "\n".join(sources)
    assert "barge_in_mid_sentence.json" in text
    assert "play_scenario" in text
    assert "torch" not in text
    assert "aiortc" not in text
    assert "no lip-sync" in text.lower()
    assert notebook["nbformat"] == 4
