# duplex-avatar-engine

[English](README.md) | [中文](README.zh-CN.md)

面向全双工数字人的、与具体模型无关的流式运行时。内核负责时钟、听 / 想 / 说 / 打断状态机，以及按 epoch 作废进行中的说话。唇形同步模型和网络传输都只是接在内核外面的适配器。

这不是另一个唇形同步模型。

## 当前状态（v0.1）

本仓库是 v0.1 基础：确定性内核、离线场景回放、测试，以及一个桩驱动。

已包含：

- 会话内核，状态为 `IDLE`、`LISTENING`、`THINKING`、`SPEAKING`、`INTERRUPTING`
- 单调递增的 epoch。打断会推进 epoch，并丢弃旧 epoch 上尚未完成的音频和帧
- 确定性的音频主时钟（模拟时间，不是墙上时钟）
- PCM 分块器，以及只属于当前 epoch 的滑动音频窗
- 过渡混音器，打断收敛时间为 150–300 ms（默认 200 ms）
- JSON 场景播放器，含一句说到一半被打断的样例
- 指标：首帧时间（TTFF）、打断收敛时间、推理耗时 P95、丢帧率、旧 epoch 泄漏计数
- 一个确定性的桩 `AvatarDriver`（固定推理延迟，用 RMS 做调试信号）
- 一份文本报告，以及一张很小的 SVG 状态时间线，用来对照正常说话和句中打断

未包含：

- 本仓库不包含真实的唇形同步模型。MuseTalk 是计划中的适配器，不是本仓库的一部分。
- 本仓库不包含 WebRTC。WebRTC 或 WebSocket 适配器计划在后续版本中再做。
- 没有模型权重，没有 GPU 推理，也没有实时媒体管线。

场景播放器打印的数字，是这个桩在模拟时钟上的测量值，用来对照下面的 v0.1 目标。它们不是生产环境的延迟结果。

## 快速开始

需要 Python 3.11 及以上。运行时本身没有第三方依赖。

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

请在仓库根目录执行。`reports/` 已被 git 忽略。

在 Colab 或任意笔记本里，打开 [`notebooks/barge_in_mid_sentence.ipynb`](notebooks/barge_in_mid_sentence.ipynb)。第一个代码单元会定位本仓库（如果只打开了笔记本，则会克隆仓库），并播放句中打断场景。它不会下载模型。

如需重新生成很短的 WAV 夹具：

```bash
python scripts/generate_fixtures.py
```

`reply_a.wav`（2.0 秒）和 `reply_b.wav`（1.5 秒）是 16 kHz 单声道 PCM16。每个 20 ms 分块是一个常数电平。它们是夹具，不是语音。

## 架构

共五层。状态表和 epoch 时间线见 [docs/architecture.md](docs/architecture.md)。

1. **I/O 适配器。** 目前是离线 JSON 场景。WebRTC 以后再做，本仓库里没有。
2. **内核。** `DeterministicClock`、`Session`、分块器、滑动窗。只有会话对象能改状态和 epoch。
3. **驱动。** `AvatarDriver` 协议。v0.1 只实现了 `StubAvatarDriver`。[docs/avatar_driver.ts](docs/avatar_driver.ts) 是同一份契约的 TypeScript 草稿，不是已交付的运行时。
4. **混音器。** 空闲与聆听循环、打断收敛、以音频时钟为基准的帧网格。
5. **指标。** TTFF、收敛时间、推理 P95、丢帧率，以及旧 epoch 泄漏计数。

打断时 epoch 增加，旧 epoch 上在途的音频、驱动队列和帧都会被丢掉。输出门只在帧的 epoch 等于当前会话 epoch 时才提交该帧。泄漏计数是已提交帧里违反这条规则的数量，必须保持为 0。

## 指标目标

这些是运行时的工程目标，不是已经达成的生产结果。随仓库附带的场景会检查其中适用的上限。测试通过，只说明桩管线在模拟时钟上达到了上限。零权重的桩理应如此。

| 指标 | 目标 |
| --- | --- |
| TTFF | < 250 ms |
| 打断收敛 | 150–300 ms |
| 推理 P95 | < 35 ms（25 fps 的一帧是 40 ms） |
| 丢帧率 | < 2% |
| 旧 epoch 泄漏计数 | 0（硬性不变量） |

## 路线图

| 版本 | 内容 |
| --- | --- |
| v0.1（本仓库） | 内核、epoch 取消、滑动窗、过渡混音器、JSON 回放、桩驱动、正常说话与句中打断的对照报告 |
| v0.2 | 在 `AvatarDriver` 后接一个真实模型，稳定驱动契约，一键 Colab 笔记本和记分板模板 |
| v0.3 | 在专用云 GPU 上做 WebRTC/WebSocket 适配器。内核仍然只负责时钟、状态机和 epoch |

v0.2 和 v0.3 还没有开始。

## 测试

```bash
pytest
```

CI 会跑同一条命令，然后播放句中打断场景和对照报告。epoch 测试会故意使用一个在 `reset` 之后仍继续吐出旧 epoch 帧的驱动，确认这些帧进不了输出，并且泄漏计数仍为 0。

## 许可证

[MIT](LICENSE)
