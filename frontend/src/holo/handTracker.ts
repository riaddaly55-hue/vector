/** The page's side of the hand-tracking thread: always the newest frame, never a queue. */
import { fetchModel } from "../perception/api";
import { HAND_MODEL } from "../perception/engine";
import type { RawHand } from "../perception/observe";
import type { FromWorker, ToWorker } from "./hands.worker";

export interface Tracked { hands: RawHand[]; at: number; ms: number }

export class HandTracker {
  private worker: Worker | null = null;
  private busy = false;
  private stopped = false;
  private giveUp: ((e: Error) => void) | null = null;
  private handle = 0;
  /** when the newest picture that nobody has read yet was taken */
  private fresh: number | null = null;
  private video: HTMLVideoElement | null = null;
  delegate: "GPU" | "CPU" | null = null;
  onHands: ((r: Tracked) => void) | null = null;
  onFailure: ((reason: string) => void) | null = null;

  async start(): Promise<void> {
    const model = await fetchModel(HAND_MODEL);
    if (this.stopped) throw new Error("stopped");
    const worker = new Worker(new URL("./hands.worker.ts", import.meta.url), { type: "module" });
    this.worker = worker;
    await new Promise<void>((done, fail) => {
      this.giveUp = fail;
      const broken = (reason: string) => {
        fail(new Error(reason));
        this.onFailure?.(reason);
      };
      worker.onerror = (e) => broken(e.message || "the hand tracker stopped");
      worker.onmessageerror = () => broken("the hand tracker sent something unreadable");
      worker.onmessage = (e: MessageEvent<FromWorker>) => {
        const m = e.data;
        if (m.type === "ready") {
          this.delegate = m.delegate;
          done();
        } else if (m.type === "failed") {
          this.busy = false;
          broken(m.reason);
        } else {
          this.busy = false;
          this.read(); // the next picture goes over before this one is drawn
          this.onHands?.(m);
        }
      };
      this.post({ type: "init", model }, [model.buffer]);
    });
  }

  private post(m: ToWorker, move: Transferable[] = []): void {
    this.worker?.postMessage(m, move);
  }

  /** Follow a video: each new picture goes to the thread, unless it is still reading the last one. */
  follow(video: HTMLVideoElement): void {
    this.video = video;
    const next = (now: number, meta?: VideoFrameCallbackMetadata) => {
      if (this.video !== video || !this.worker) return;
      this.handle = video.requestVideoFrameCallback(next);
      // when the camera took the picture, if the browser knows it, else when it was handed to the page
      this.fresh = meta?.captureTime ?? now;
      this.read();
    };
    this.handle = video.requestVideoFrameCallback(next);
  }

  private read(): void {
    const { video, fresh: at } = this;
    if (this.busy || at === null || !video?.videoWidth) return;
    this.busy = true;
    this.fresh = null;
    createImageBitmap(video).then(
      (image) => (this.worker ? this.post({ type: "frame", image, at }, [image]) : image.close()),
      () => (this.busy = false),
    );
  }

  stop(): void {
    this.stopped = true;
    this.giveUp?.(new Error("stopped"));
    this.video?.cancelVideoFrameCallback(this.handle);
    this.video = null;
    this.worker?.terminate();
    this.worker = null;
    this.busy = false;
    this.fresh = null;
  }
}
