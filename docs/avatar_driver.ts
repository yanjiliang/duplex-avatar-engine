/**
 * Contract sketch for a future non-Python adapter.
 *
 * v0.1 implements this protocol in Python only (`duplex_avatar.types.AvatarDriver`
 * and `StubAvatarDriver`). This file is not a TypeScript runtime, is not built,
 * and does not talk to a lip-sync model or a WebRTC stack.
 */

export type SessionState =
  | "IDLE"
  | "LISTENING"
  | "THINKING"
  | "SPEAKING"
  | "INTERRUPTING";

export type ControlEvent =
  | "user_speech_start"
  | "user_speech_end"
  | "agent_turn_start"
  | "barge_in"
  | "agent_turn_end";

export type FrameKind = "speech" | "idle" | "listen" | "interrupt";

/** Little-endian signed 16-bit mono PCM owned by one epoch. */
export interface AudioChunk {
  epoch: number;
  seq: number;
  ptsMs: number;
  sampleRate: number;
  pcm16: Uint8Array;
}

/**
 * `energy` is a stub debug signal in [0, 1] (RMS of the sampled chunk).
 * It is not a viseme and not lip-sync output.
 */
export interface VideoFrame {
  epoch: number;
  ptsMs: number;
  seq: number;
  kind: FrameKind;
  energy: number;
}

export interface AvatarDriver {
  warmup(config: Record<string, unknown>): void | Promise<void>;
  pushAudio(chunk: AudioChunk): void | Promise<void>;
  pullFrame(ptsMs: number, epoch: number): VideoFrame | null | Promise<VideoFrame | null>;
  /**
   * Abort in-flight inference, clear the queue, and adopt `newEpoch`.
   * `nowMs` is the audio-master time of the cancel. The return value is
   * PCM bytes whose chunks had not started (`ptsMs >= nowMs`).
   */
  reset(newEpoch: number, nowMs?: number): number | Promise<number>;
}
