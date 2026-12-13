/**
 * Plays the selected voice's audio (Supertonic 3 M3, PCM16 from the gateway) gaplessly with Web Audio.
 * There is no other voice: no browser speech synthesis and no fallback of any kind.
 */

export interface PlayerStats {
  chunks: number;
  underruns: number;
  scheduledS: number;
}

export class VoicePlayer {
  private ctx: AudioContext | null = null;
  private next = 0;
  private sources = new Set<AudioBufferSourceNode>();
  private endTimer: ReturnType<typeof setTimeout> | null = null;
  private playing = false;
  readonly stats: PlayerStats = { chunks: 0, underruns: 0, scheduledS: 0 };

  constructor(
    private readonly onPlaying: (playing: boolean) => void,
    private readonly onLevel: (level: number) => void = () => undefined,
  ) {}

  /** Called from the same user gesture that starts voice, so the browser allows audio output. */
  unlock(): void {
    if (!this.ctx) this.ctx = new AudioContext();
    if (this.ctx.state === "suspended") void this.ctx.resume();
  }

  enqueue(pcm: ArrayBuffer, sampleRate: number): void {
    this.unlock();
    const ctx = this.ctx!;
    const samples = new Int16Array(pcm);
    if (!samples.length) return;
    const buffer = ctx.createBuffer(1, samples.length, sampleRate);
    const data = buffer.getChannelData(0);
    let energy = 0;
    samples.forEach((v, i) => {
      const x = v / 0x8000;
      data[i] = x;
      energy += x * x;
    });
    const now = ctx.currentTime;
    if (this.playing && this.next < now) this.stats.underruns += 1; // the previous chunk ran dry
    const start = Math.max(now + 0.04, this.next);
    const src = ctx.createBufferSource();
    src.buffer = buffer;
    src.connect(ctx.destination);
    src.start(start);
    src.onended = () => this.sources.delete(src);
    this.sources.add(src);
    this.next = start + buffer.duration;
    this.stats.chunks += 1;
    this.stats.scheduledS += buffer.duration;
    this.onLevel(Math.min(1, Math.sqrt(energy / samples.length) * 4));
    if (!this.playing) {
      this.playing = true;
      this.onPlaying(true);
    }
    if (this.endTimer) clearTimeout(this.endTimer);
    this.endTimer = setTimeout(() => this.finish(), (this.next - now) * 1000 + 30);
  }

  /** Barge-in or stop: silence immediately. */
  stop(): void {
    for (const s of this.sources) {
      try {
        s.stop();
      } catch {
        /* already stopped */
      }
    }
    this.sources.clear();
    this.next = 0;
    this.finish();
  }

  close(): void {
    this.stop();
    void this.ctx?.close();
    this.ctx = null;
  }

  private finish(): void {
    if (this.endTimer) clearTimeout(this.endTimer);
    this.endTimer = null;
    if (this.playing) {
      this.playing = false;
      this.onLevel(0);
      this.onPlaying(false);
    }
  }
}
