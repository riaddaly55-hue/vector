import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { HandTracker } from "./handTracker";

vi.mock("../perception/api", () => ({ fetchModel: () => Promise.resolve(new Uint8Array(4)) }));
class FakeWorker {
  static last: FakeWorker;
  onmessage: ((e: { data: unknown }) => void) | null = null;
  sent: { type: string }[] = [];
  ended = false;
  constructor() { FakeWorker.last = this; }
  postMessage(m: { type: string }) { this.sent.push(m); }
  terminate() { this.ended = true; }
}
/** A video that hands out pictures when the test says so. */
const video = () => {
  let next: ((now: number) => void) | null = null;
  return { videoWidth: 640, requestVideoFrameCallback: (f: (now: number) => void) => ((next = f), 1), cancelVideoFrameCallback: () => (next = null), shoot: (t: number) => next?.(t) };
};

describe("hand tracker", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.stubGlobal("Worker", FakeWorker);
    vi.stubGlobal("createImageBitmap", () => Promise.resolve({ close: () => undefined }));
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });
  const ready = async () => {
    const tk = new HandTracker();
    const started = tk.start();
    await vi.advanceTimersByTimeAsync(0);
    FakeWorker.last.onmessage!({ data: { type: "ready", delegate: "CPU", ms: 1 } });
    await started;
    return tk;
  };

  it("gives up when the thread never gets ready", async () => {
    const failed = new HandTracker().start().catch((e: Error) => e.message);
    await vi.advanceTimersByTimeAsync(61_000);
    expect(await failed).toContain("did not start");
  });

  it("sends the newest picture only, one at a time", async () => {
    const tk = await ready(), v = video(), got: number[] = [];
    tk.onHands = (r) => got.push(r.at);
    tk.follow(v as unknown as HTMLVideoElement);
    for (const t of [10, 20, 30]) v.shoot(t);
    await vi.advanceTimersByTimeAsync(0);
    const frames = () => FakeWorker.last.sent.filter((m) => m.type === "frame") as unknown as { at: number }[];
    expect(frames().map((f) => f.at)).toEqual([10]);
    FakeWorker.last.onmessage!({ data: { type: "hands", hands: [], at: 10, ms: 5 } });
    await vi.advanceTimersByTimeAsync(0);
    expect(frames().map((f) => f.at)).toEqual([10, 30]);
    expect(got).toEqual([10]);
  });

  it("reports a thread that stops answering, and stays quiet once stopped", async () => {
    const tk = await ready(), v = video(), said = vi.fn();
    tk.onFailure = said;
    tk.follow(v as unknown as HTMLVideoElement);
    v.shoot(10);
    await vi.advanceTimersByTimeAsync(6_000);
    expect(said).toHaveBeenCalledWith("the hand tracker stopped answering");
    said.mockClear();
    const other = await ready();
    other.onFailure = said;
    other.follow(v as unknown as HTMLVideoElement);
    v.shoot(20);
    other.stop();
    await vi.advanceTimersByTimeAsync(10_000);
    expect(said).not.toHaveBeenCalled();
    expect(FakeWorker.last.ended).toBe(true);
  });
});
