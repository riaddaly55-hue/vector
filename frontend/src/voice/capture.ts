/**
 * Microphone capture. This is the only place in the interface that may ask for the microphone, and
 * it is only ever called from the user's explicit click on the microphone button (src/voice/client.ts).
 * The browser shows its own permission prompt and recording indicator; the HUD lights its mic button
 * for as long as the tracks are live. Audio is converted to 16 kHz PCM16 frames and streamed to the local
 * gateway; nothing is recorded or stored here.
 */

export interface Capture {
  /** mute keeps the session but stops sending audio (the track is disabled too) */
  setMuted(muted: boolean): void;
  stop(): void;
  readonly sampleRate: number;
}

export type CaptureError = "unsupported" | "denied" | "no_device" | "failed";

export class CaptureFailure extends Error {
  constructor(readonly reason: CaptureError, detail?: string) {
    super(detail ?? reason);
  }
}

export async function startCapture(
  onFrame: (pcm: ArrayBuffer) => void,
  onLevel: (level: number) => void,
): Promise<Capture> {
  const media = navigator.mediaDevices;
  if (!media?.getUserMedia || typeof AudioWorkletNode === "undefined") throw new CaptureFailure("unsupported");
  let stream: MediaStream;
  try {
    stream = await media.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      video: false,
    });
  } catch (err) {
    const name = (err as DOMException)?.name;
    if (name === "NotAllowedError" || name === "SecurityError") throw new CaptureFailure("denied");
    if (name === "NotFoundError" || name === "OverconstrainedError") throw new CaptureFailure("no_device");
    throw new CaptureFailure("failed", String(err));
  }
  let ctx: AudioContext;
  try {
    ctx = new AudioContext({ sampleRate: 16000 });
  } catch {
    ctx = new AudioContext(); // the worklet decimates any rate to 16 kHz
  }
  try {
    await ctx.audioWorklet.addModule(new URL("./pcm-worklet.js", import.meta.url));
  } catch (err) {
    stream.getTracks().forEach((t) => t.stop());
    void ctx.close();
    throw new CaptureFailure("failed", String(err));
  }
  const source = ctx.createMediaStreamSource(stream);
  const node = new AudioWorkletNode(ctx, "vector-pcm16", { numberOfInputs: 1, numberOfOutputs: 0 });
  let muted = false;
  let stopped = false;
  node.port.onmessage = (e: MessageEvent<{ pcm: ArrayBuffer; level: number }>) => {
    if (stopped) return;
    onLevel(muted ? 0 : e.data.level);
    if (!muted) onFrame(e.data.pcm);
  };
  source.connect(node);
  if (ctx.state === "suspended") await ctx.resume();
  return {
    sampleRate: ctx.sampleRate,
    setMuted(m: boolean) {
      muted = m;
      stream.getAudioTracks().forEach((t) => (t.enabled = !m));
    },
    stop() {
      if (stopped) return;
      stopped = true;
      node.port.onmessage = null;
      source.disconnect();
      stream.getTracks().forEach((t) => t.stop()); // the browser's recording indicator goes out here
      void ctx.close();
    },
  };
}
