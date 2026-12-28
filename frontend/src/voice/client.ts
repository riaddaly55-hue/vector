/**
 * Voice session client: the microphone, the local gateway's voice socket (/api/v1/voice) and the player.
 *
 * Privacy contract (tested in src/test/voice.test.ts):
 * - the microphone is requested only by `start()`, which the HUD calls from the user's click on the mic
 *   button; nothing else in the interface can switch it on;
 * - the mic indicator (the button's live state and the motion controller's `micIndicator`) is on for exactly
 *   as long as the browser capture is live;
 * - audio frames are sent only after the gateway accepted `session.start` with the user's consent, and never
 *   while muted;
 * - stop (button, Esc, or leaving the page) stops the tracks, closes the socket and lights everything off;
 * - replies are spoken only by the selected voice streamed from the gateway; if it is unavailable, the reply
 *   stays text and the reason is shown. There is no speech-synthesis fallback.
 */
import { getToken } from "../api/client";
import { CaptureFailure, startCapture, type Capture } from "./capture";
import { VoicePlayer } from "./player";

export const VOICE_PROTOCOL = "vector.voice.v1";

export type VoiceStatus = "off" | "starting" | "live" | "error";
export type VoiceStage = "idle" | "awaiting_wake" | "listening" | "transcribing" | "thinking" | "speaking";

export interface VoiceView {
  status: VoiceStatus;
  muted: boolean;
  stage: VoiceStage;
  /** words heard so far (partial) or the last final transcript */
  heard: string;
  heardFinal: boolean;
  /** last problem, as a message key and detail; null when fine */
  problem: { code: string; detail?: string } | null;
  voiceAvailable: boolean;
  wakeMode: boolean;
}

export interface SocketLike {
  binaryType: string;
  readyState: number;
  onopen: (() => void) | null;
  onmessage: ((e: { data: unknown }) => void) | null;
  onclose: (() => void) | null;
  onerror: (() => void) | null;
  send(data: string | ArrayBuffer): void;
  close(): void;
}

export interface PlayerLike {
  unlock(): void;
  enqueue(pcm: ArrayBuffer, sampleRate: number): void;
  stop(): void;
  close(): void;
}

export interface VoiceDeps {
  socket?: (url: string, protocols: string[]) => SocketLike;
  capture?: typeof startCapture;
  player?: (onPlaying: (p: boolean) => void, onLevel: (l: number) => void) => PlayerLike;
  token?: () => string | null;
  url?: () => string;
}

export interface VoiceHooks {
  /** mic indicator for the motion controller: true exactly while the microphone is live */
  onMic?: (on: boolean) => void;
  onInputLevel?: (level: number) => void;
  onSpeech?: (active: boolean, level: number) => void;
  /** a voice turn reached Core's terminal event (the conversation can be reloaded) */
  onTurnDone?: (conversationId: string | null) => void;
  /** every event of the voice connection except audio (docs/interface-contract.md lists them) */
  onEvent?: (event: Record<string, unknown> & { type: string }) => void;
  /** the voice connection ended, for any reason */
  onClosed?: () => void;
}

const OFF: VoiceView = {
  status: "off", muted: false, stage: "idle", heard: "", heardFinal: false, problem: null,
  voiceAvailable: true, wakeMode: false,
};

/** audio heard while the gateway loads its models (first use: several seconds) is kept, in memory only, so the
 * first words are not lost; at most this many 32 ms frames (15 s), discarded on stop */
const MAX_PENDING_FRAMES = 469;

const TERMINAL = new Set(["chat.complete", "chat.incomplete", "chat.blocked", "chat.clarification", "chat.failed", "chat.cancelled"]);

export class VoiceClient {
  private view: VoiceView = { ...OFF };
  private listeners = new Set<(v: VoiceView) => void>();
  private socket: SocketLike | null = null;
  private capture: Capture | null = null;
  private player: PlayerLike | null = null;
  private ready = false;
  private pendingAudio: { sampleRate: number } | null = null;
  private generation = 0;
  private pendingFrames: ArrayBuffer[] = [];
  private leaving = false;

  constructor(private readonly deps: VoiceDeps = {}, private readonly hooks: VoiceHooks = {}) {}

  get state(): VoiceView {
    return this.view;
  }

  subscribe(fn: (v: VoiceView) => void): () => void {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  }

  private set(patch: Partial<VoiceView>): void {
    this.view = { ...this.view, ...patch };
    for (const fn of this.listeners) fn(this.view);
  }

  /** Must be called from a user gesture (the mic button). Asks the browser for the microphone. */
  async start(opts: { wakeMode?: boolean } = {}): Promise<void> {
    if (this.view.status === "starting" || this.view.status === "live") return;
    const token = (this.deps.token ?? getToken)();
    if (!token) {
      this.set({ status: "error", problem: { code: "no_token" } });
      return;
    }
    const gen = ++this.generation;
    this.set({ ...OFF, status: "starting", wakeMode: Boolean(opts.wakeMode) });
    this.player = (this.deps.player ?? ((p, l) => new VoicePlayer(p, l)))(
      (playing) => this.onPlaying(playing),
      (level) => this.hooks.onSpeech?.(true, level),
    );
    this.player.unlock(); // same gesture: audio output is allowed
    try {
      this.capture = await (this.deps.capture ?? startCapture)(
        (pcm) => this.sendFrame(pcm),
        (level) => this.hooks.onInputLevel?.(level),
      );
    } catch (err) {
      const reason = err instanceof CaptureFailure ? err.reason : "failed";
      this.teardown();
      this.set({ status: "error", problem: { code: `mic_${reason}` } });
      return;
    }
    if (gen !== this.generation) return void this.capture?.stop();
    this.hooks.onMic?.(true); // the microphone is physically on from here: the indicator lights now
    this.set({ status: "live" });
    const url = (this.deps.url ?? defaultUrl)();
    const socket = (this.deps.socket ?? ((u, p) => new WebSocket(u, p) as unknown as SocketLike))(url, [
      VOICE_PROTOCOL,
      `token.${token}`,
    ]);
    socket.binaryType = "arraybuffer";
    this.socket = socket;
    socket.onopen = () =>
      socket.send(JSON.stringify({ type: "session.start", consent: { microphone: true }, wake_mode: Boolean(opts.wakeMode) }));
    socket.onmessage = (e) => this.onMessage(e.data);
    socket.onclose = () => {
      if (this.socket === socket && this.view.status !== "off") {
        this.teardown();
        this.set({ status: "error", problem: { code: "socket_closed" }, stage: "idle" });
      }
    };
    socket.onerror = () => undefined;
  }

  stop(): void {
    if (this.view.status === "off") return;
    this.generation++;
    const s = this.socket;
    if (s && s.readyState === 1) {
      s.send(JSON.stringify({ type: "mic.state", on: false }));
      s.send(JSON.stringify({ type: "session.stop" }));
    }
    this.teardown();
    this.set({ ...OFF });
  }

  setMuted(muted: boolean): void {
    if (this.view.status !== "live") return;
    this.capture?.setMuted(muted);
    this.json({ type: "mic.state", on: true, muted });
    this.set({ muted });
  }

  cancelTurn(): void {
    this.player?.stop();
    this.json({ type: "turn.cancel" });
  }

  /** What the interface shows: commands about "it" and requests about the open model use this. */
  sendContext(ctx: { model_open: boolean; studio?: unknown; conversation_id?: string; showing?: string }): void {
    if (this.ready) this.json({ type: "ui.context", ...ctx });
  }

  /** What is open could not do the last spoken command: VECTOR says so. */
  unable(): void {
    this.json({ type: "ui.unable" });
  }

  /** A button of the approval card was pressed; Guardian has the decision already. */
  decided(approvalId: string, approve: boolean): void {
    this.json({ type: "approval.decided", approval_id: approvalId, approve });
  }

  /** Switch the microphone off once VECTOR has finished its sentence. */
  stopAfterSpeech(): void {
    this.capture?.setMuted(true);
    this.leaving = true;
    setTimeout(() => { if (this.leaving) this.stop(); }, 6000);
  }

  setWakeMode(enabled: boolean): void {
    this.json({ type: "wake.mode", enabled });
  }

  dispose(): void {
    this.stop();
    this.listeners.clear();
  }

  private teardown(): void {
    const was = this.ready;
    this.ready = false;
    this.leaving = false;
    this.pendingFrames = [];
    const s = this.socket;
    this.socket = null; // first: nothing more is sent once stop has been decided
    this.capture?.stop();
    this.capture = null;
    this.player?.close();
    this.player = null;
    if (s) {
      s.onclose = null;
      s.onmessage = null;
      try {
        s.close();
      } catch {
        /* already closed */
      }
    }
    this.hooks.onMic?.(false);
    this.hooks.onInputLevel?.(0);
    this.hooks.onSpeech?.(false, 0);
    if (was) this.hooks.onClosed?.();
  }

  private json(obj: object): void {
    if (this.socket && this.socket.readyState === 1) this.socket.send(JSON.stringify(obj));
  }

  private sendFrame(pcm: ArrayBuffer): void {
    if (this.view.muted || !this.socket) return;
    if (!this.ready || this.socket.readyState !== 1) {
      this.pendingFrames.push(pcm);
      if (this.pendingFrames.length > MAX_PENDING_FRAMES) this.pendingFrames.shift();
      return;
    }
    this.socket.send(pcm);
  }

  private onPlaying(playing: boolean): void {
    if (!playing) this.hooks.onSpeech?.(false, 0);
    if (!playing && this.leaving) return this.stop();
    this.json({ type: "playback.state", playing });
  }

  private onMessage(data: unknown): void {
    if (data instanceof ArrayBuffer) {
      const meta = this.pendingAudio;
      this.pendingAudio = null;
      if (meta) this.player?.enqueue(data, meta.sampleRate);
      return;
    }
    let ev: Record<string, unknown>;
    try {
      ev = JSON.parse(String(data)) as Record<string, unknown>;
    } catch {
      return;
    }
    switch (ev.type) {
      case "ready":
        this.ready = true;
        this.set({ voiceAvailable: ev.voice != null, wakeMode: Boolean(ev.wake_mode) });
        this.json({ type: "mic.state", on: true, muted: this.view.muted });
        for (const f of this.pendingFrames.splice(0)) this.socket?.send(f);
        break;
      case "voice.state":
        this.set({ stage: ev.state as VoiceStage });
        break;
      case "stt.partial":
        this.set({ heard: String(ev.text ?? ""), heardFinal: false });
        break;
      case "stt.final":
        this.set({ heard: String(ev.text ?? ""), heardFinal: true });
        break;
      case "tts.chunk":
        this.pendingAudio = { sampleRate: Number(ev.sample_rate) || 44100 };
        break;
      case "playback.stop":
        this.player?.stop();
        break;
      case "voice.unavailable":
        if (ev.component === "tts") this.set({ voiceAvailable: false });
        this.set({ problem: { code: `unavailable_${String(ev.component)}`, detail: String(ev.cause ?? "") } });
        if (ev.component === "vad" || ev.component === "stt") {
          this.teardown();
          this.set({ status: "error", stage: "idle" });
        }
        break;
      case "error":
        this.set({ problem: { code: String(ev.code ?? "error") } });
        break;
      default:
        if (typeof ev.type === "string" && TERMINAL.has(ev.type)) {
          this.hooks.onTurnDone?.(typeof ev.conversation_id === "string" ? ev.conversation_id : null);
        }
    }
    if (typeof ev.type === "string") this.hooks.onEvent?.(ev as Record<string, unknown> & { type: string });
  }
}

function defaultUrl(): string {
  const scheme = window.location.protocol === "https:" ? "wss" : "ws";
  return `${scheme}://${window.location.host}/api/v1/voice`;
}
