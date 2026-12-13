import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { App } from "../App";
import { motion } from "../motion/controller";
import { CaptureFailure } from "../voice/capture";
import { VoiceClient, type PlayerLike, type SocketLike } from "../voice/client";
import { caps, mockFetch, status, TOKEN } from "./fixtures";

class FakeSocket implements SocketLike {
  binaryType = "blob";
  readyState = 0;
  sent: (string | ArrayBuffer)[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((e: { data: unknown }) => void) | null = null;
  onclose: (() => void) | null = null;
  onerror: (() => void) | null = null;
  constructor(readonly url: string, readonly protocols: string[]) {}
  send(data: string | ArrayBuffer) {
    this.sent.push(data);
  }
  close() {
    this.readyState = 3;
  }
  open() {
    this.readyState = 1;
    this.onopen?.();
  }
  push(ev: object | ArrayBuffer) {
    this.onmessage?.({ data: ev instanceof ArrayBuffer ? ev : JSON.stringify(ev) });
  }
  json(): Record<string, unknown>[] {
    return this.sent.filter((d): d is string => typeof d === "string").map((d) => JSON.parse(d) as Record<string, unknown>);
  }
  frames(): number {
    return this.sent.filter((d) => d instanceof ArrayBuffer).length;
  }
}

function setup(opts: { fail?: "denied" | "no_device" } = {}) {
  const sockets: FakeSocket[] = [];
  const capture = { muted: false, stopped: false, onFrame: (_p: ArrayBuffer) => undefined as void, calls: 0 };
  const player = { enqueued: [] as number[], stops: 0, closed: false };
  const mic: boolean[] = [];
  const turns: (string | null)[] = [];
  const client = new VoiceClient(
    {
      token: () => TOKEN,
      url: () => "ws://127.0.0.1:8765/api/v1/voice",
      socket: (url, protocols) => {
        const s = new FakeSocket(url, protocols);
        sockets.push(s);
        return s;
      },
      capture: async (onFrame) => {
        capture.calls += 1;
        if (opts.fail) throw new CaptureFailure(opts.fail);
        capture.onFrame = onFrame;
        return {
          sampleRate: 16000,
          setMuted: (m: boolean) => void (capture.muted = m),
          stop: () => void (capture.stopped = true),
        };
      },
      player: (): PlayerLike => ({
        unlock: () => undefined,
        enqueue: (_pcm, rate) => void player.enqueued.push(rate),
        stop: () => void (player.stops += 1),
        close: () => void (player.closed = true),
      }),
    },
    { onMic: (on) => mic.push(on), onTurnDone: (cid) => turns.push(cid) },
  );
  return { client, sockets, capture, player, mic, turns };
}

const frame = () => new Int16Array(512).buffer;

describe("voice client", () => {
  it("asks for the microphone only on start, and sends audio only after consent was accepted", async () => {
    const h = setup();
    expect(h.capture.calls).toBe(0); // constructing the client does nothing
    await act(() => h.client.start());
    expect(h.capture.calls).toBe(1);
    expect(h.mic).toEqual([true]); // the indicator lights as soon as the microphone is live
    const s = h.sockets[0]!;
    expect(s.protocols).toEqual(["vector.voice.v1", `token.${TOKEN}`]);
    expect(s.url).not.toContain(TOKEN); // the token never travels in the URL
    h.capture.onFrame(frame());
    expect(s.frames()).toBe(0); // socket not open yet: kept in memory
    s.open();
    expect(s.json()[0]).toEqual({ type: "session.start", consent: { microphone: true }, wake_mode: false });
    h.capture.onFrame(frame());
    expect(s.frames()).toBe(0); // not ready yet: the gateway has not accepted the session
    s.push({ type: "ready", voice: "supertonic-3/M3", wake_mode: false });
    expect(s.json().at(-1)).toEqual({ type: "mic.state", on: true, muted: false });
    expect(s.frames()).toBe(2); // the first words, heard while the models loaded, follow consent and mic.state
    expect(s.sent.indexOf(s.sent.find((d) => d instanceof ArrayBuffer)!)).toBeGreaterThan(1);
    h.capture.onFrame(frame());
    expect(s.frames()).toBe(3);
  });

  it("mute stops the audio, stop switches everything off", async () => {
    const h = setup();
    await act(() => h.client.start());
    const s = h.sockets[0]!;
    s.open();
    s.push({ type: "ready", voice: "supertonic-3/M3" });
    act(() => h.client.setMuted(true));
    expect(h.capture.muted).toBe(true);
    expect(s.json().at(-1)).toEqual({ type: "mic.state", on: true, muted: true });
    h.capture.onFrame(frame());
    expect(s.frames()).toBe(0);
    act(() => h.client.stop());
    expect(s.sent.at(-1)).toBe(JSON.stringify({ type: "session.stop" })); // nothing after stop
    const tail = s.json().slice(-2);
    expect(tail).toEqual([{ type: "mic.state", on: false }, { type: "session.stop" }]);
    expect(h.capture.stopped).toBe(true);
    expect(h.player.closed).toBe(true);
    expect(h.mic).toEqual([true, false]);
    expect(h.client.state.status).toBe("off");
  });

  it("a denied permission leaves the microphone off and opens no connection", async () => {
    const h = setup({ fail: "denied" });
    await act(() => h.client.start());
    expect(h.sockets).toHaveLength(0);
    expect(h.mic).not.toContain(true);
    expect(h.client.state).toMatchObject({ status: "error", problem: { code: "mic_denied" } });
  });

  it("plays the selected voice's audio, stops on barge-in and reports turns", async () => {
    const h = setup();
    await act(() => h.client.start());
    const s = h.sockets[0]!;
    s.open();
    s.push({ type: "ready", voice: "supertonic-3/M3" });
    act(() => {
      s.push({ type: "stt.final", text: "what time is it", language: "en" });
      s.push({ type: "tts.chunk", seq: 0, sample_rate: 44100 });
      s.push(new Int16Array(441).buffer);
    });
    expect(h.client.state.heard).toBe("what time is it");
    expect(h.player.enqueued).toEqual([44100]);
    s.push(new Int16Array(441).buffer); // audio without its tts.chunk header is ignored
    expect(h.player.enqueued).toHaveLength(1);
    s.push({ type: "playback.stop", reason: "barge_in" });
    expect(h.player.stops).toBe(1);
    s.push({ type: "chat.complete", conversation_id: "c1" });
    expect(h.turns).toEqual(["c1"]);
  });

  it("an unavailable voice is reported, never replaced", async () => {
    const h = setup();
    await act(() => h.client.start());
    const s = h.sockets[0]!;
    s.open();
    act(() => s.push({ type: "voice.unavailable", component: "tts", cause: "model_missing" }));
    expect(h.client.state.voiceAvailable).toBe(false);
    expect(h.client.state.problem).toEqual({ code: "unavailable_tts", detail: "model_missing" });
    expect(h.client.state.status).toBe("live"); // listening still works; replies stay text
    act(() => s.push({ type: "voice.unavailable", component: "stt", cause: "model_missing" }));
    expect(h.client.state.status).toBe("error");
    expect(h.mic.at(-1)).toBe(false);
  });

  it("a closed connection switches the microphone off", async () => {
    const h = setup();
    await act(() => h.client.start());
    const s = h.sockets[0]!;
    s.open();
    act(() => s.onclose?.());
    expect(h.capture.stopped).toBe(true);
    expect(h.mic).toEqual([true, false]);
    expect(h.client.state.problem?.code).toBe("socket_closed");
  });
});

describe("mic button", () => {
  const routes = {
    "/api/v1/system/status": { ...status, chat_enabled: true },
    "/api/v1/capabilities": caps,
    "/api/v1/guardian/approvals": { items: [] },
  };

  function boot(extra: Record<string, unknown>) {
    sessionStorage.setItem("vector.token", TOKEN);
    mockFetch({ ...routes, ...extra });
    render(<App />);
    fireEvent.click(screen.getByRole("button", { name: "Open workspaces" }));
  }

  it("stays disabled, and never live, while the voice models are not installed", async () => {
    boot({ "/api/v1/voice/status": { enabled: true, ready: false } });
    const mic = await screen.findByRole("button", { name: /Voice input — Voice models are not installed/ });
    expect(mic).toBeDisabled();
    expect(mic).not.toHaveAttribute("data-live");
    expect(motion.snapshot().micIndicator).toBe(false);
  });

  it("is offered when voice is ready, and a click is what asks for the microphone", async () => {
    const getUserMedia = vi.fn().mockRejectedValue(Object.assign(new Error("denied"), { name: "NotAllowedError" }));
    Object.defineProperty(navigator, "mediaDevices", { configurable: true, value: { getUserMedia } });
    vi.stubGlobal("AudioWorkletNode", class {});
    vi.stubGlobal("AudioContext", class { state = "running"; resume() { return Promise.resolve(); } close() { return Promise.resolve(); } });
    boot({ "/api/v1/voice/status": { enabled: true, ready: true } });
    const mic = await screen.findByRole("button", { name: /Start voice/ });
    await waitFor(() => expect(mic).toBeEnabled());
    expect(getUserMedia).not.toHaveBeenCalled();
    fireEvent.click(mic);
    await waitFor(() => expect(getUserMedia).toHaveBeenCalledTimes(1));
    expect(getUserMedia.mock.calls[0]![0]).toMatchObject({ video: false });
    expect(await screen.findByTestId("voice-status")).toHaveTextContent("Microphone permission was denied");
    expect(mic).not.toHaveAttribute("data-live");
    expect(motion.snapshot().micIndicator).toBe(false);
    vi.unstubAllGlobals();
  });
});
