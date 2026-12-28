/**
 * The camera, and the single source of truth for whether it is capturing.
 *
 * - Off by default. `start()` must be called from a user action (a click on "Allow and start"); nothing in
 *   the application starts the camera on its own, and a Core request only shows a prompt.
 * - `capturing` is derived from the capture tracks themselves (`readyState === "live"`), re-checked on
 *   every track event and every 500 ms, so the indicator can never say "off" while a track is live.
 * - `pause()` pauses *analysis* only. The tracks stay live, so the indicator keeps saying the camera is on.
 * - `stop()` stops every track and detaches the stream. The tab becoming hidden also stops the camera:
 *   there is no background capture.
 * - A stop also ends a start that still waits for the browser's question or for the first picture, and
 *   only one start can be under way: a camera that answers too late is switched off again at once.
 * - The gateway must accept the consent and the start (it refuses when the camera is disabled in the
 *   settings); without its yes the camera does not run.
 * - Frames stay in this page. Consent and state changes are reported to the gateway (Guardian audit);
 *   device names are never reported.
 */
import { perceptionApi } from "./api";
import type { CameraEvent } from "./types";

export type CameraPhase = "off" | "requesting" | "live" | "error";
export type CameraProblem = "unsupported" | "insecure" | "denied" | "no_device" | "in_use" | "disconnected" | "policy" | "failed";

export interface CameraSettings { width: number; height: number; fps: number; facing: string }
export interface CameraDevice { id: string; label: string }

export interface CameraView {
  phase: CameraPhase;
  /** true exactly when at least one capture track is live */
  capturing: boolean;
  /** analysis paused (the camera itself may still be capturing) */
  paused: boolean;
  consent: boolean;
  settings: CameraSettings | null;
  problem: CameraProblem | null;
  devices: CameraDevice[];
  deviceId: string | null;
}

export interface StartOptions { deviceId?: string | null; width?: number; height?: number; fps?: number }

type Reporter = (type: CameraEvent, detail?: Record<string, string | number | boolean | null>) => unknown;

const defaultReporter: Reporter = (type, detail) => perceptionApi.event(type, detail);

export function problemOf(err: unknown): CameraProblem {
  const name = err instanceof DOMException || err instanceof Error ? err.name : "";
  if (name === "NotAllowedError" || name === "PermissionDeniedError" || name === "SecurityError") return "denied";
  if (name === "NotFoundError" || name === "OverconstrainedError" || name === "DevicesNotFoundError") return "no_device";
  if (name === "NotReadableError" || name === "TrackStartError" || name === "AbortError") return "in_use";
  return "failed";
}

export class CameraController {
  private stream: MediaStream | null = null;
  private listeners = new Set<() => void>();
  /** the start that counts; every start and stop makes the earlier ones void */
  private run = 0;
  /** the gateway's answer to the consent */
  private agreed: Promise<boolean> = Promise.resolve(true);
  private timer: ReturnType<typeof setInterval> | null = null;
  private view: CameraView = {
    phase: "off", capturing: false, paused: false, consent: false, settings: null, problem: null, devices: [], deviceId: null,
  };
  /** the element frames are shown in; owned by the workspace, attached while it is mounted */
  video: HTMLVideoElement | null = null;

  constructor(private reporter: Reporter = defaultReporter, private doc: Document | null = typeof document === "undefined" ? null : document) {
    this.doc?.addEventListener("visibilitychange", this.onVisibility);
  }

  /** Tell the gateway; false when it refused or could not be reached. */
  private async report(type: CameraEvent, detail?: Record<string, string | number | boolean | null>): Promise<boolean> {
    try {
      await (detail ? this.reporter(type, detail) : this.reporter(type));
      return true;
    } catch {
      return false;
    }
  }

  get state(): CameraView {
    return this.view;
  }

  subscribe = (fn: () => void): (() => void) => {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  };

  getSnapshot = (): CameraView => this.view;

  private set(patch: Partial<CameraView>): void {
    this.view = { ...this.view, ...patch };
    for (const fn of this.listeners) fn();
  }

  /** Re-derive `capturing` from the tracks. Called on every track event and on a timer while a stream exists. */
  check = (): void => {
    const live = !!this.stream && this.stream.getVideoTracks().some((t) => t.readyState === "live");
    if (live !== this.view.capturing) this.set({ capturing: live });
    if (!live && this.stream && this.view.phase === "live") this.lost();
  };

  static supported(): boolean {
    return typeof navigator !== "undefined" && !!navigator.mediaDevices?.getUserMedia;
  }

  /** Record the user's consent (called from the consent dialog's confirm button). */
  grantConsent(): void {
    this.set({ consent: true });
    // said again with every "Allow": the gateway forgets it when it is restarted
    this.agreed = this.report("consent_granted", { source: "workspace" });
  }

  revokeConsent(): void {
    this.stop("consent_revoked");
    this.set({ consent: false });
    void this.report("consent_revoked");
  }

  async listDevices(): Promise<CameraDevice[]> {
    if (!navigator.mediaDevices?.enumerateDevices) return [];
    const all = await navigator.mediaDevices.enumerateDevices();
    const devices = all
      .filter((d) => d.kind === "videoinput")
      .map((d, i) => ({ id: d.deviceId, label: d.label || `Camera ${i + 1}` }));
    this.set({ devices });
    return devices;
  }

  /** Start capturing. Must follow a user action; refuses without consent. */
  async start(opts: StartOptions = {}): Promise<boolean> {
    if (!this.view.consent) throw new Error("camera consent has not been given");
    this.stop("restart");
    const run = this.run;
    const over = () => run !== this.run;
    if (typeof window !== "undefined" && !window.isSecureContext) {
      this.set({ phase: "error", problem: "insecure" });
      return false;
    }
    if (!CameraController.supported()) {
      this.set({ phase: "error", problem: "unsupported" });
      return false;
    }
    this.set({ phase: "requesting", problem: null, paused: false });
    const video: MediaTrackConstraints = {
      width: { ideal: opts.width ?? 640 },
      height: { ideal: opts.height ?? 480 },
      frameRate: { ideal: opts.fps ?? 30, max: Math.max(30, opts.fps ?? 30) },
    };
    if (!(await this.agreed)) {
      if (!over()) this.set({ phase: "error", problem: "policy" });
      return false;
    }
    if (over()) return false;
    if (opts.deviceId) video.deviceId = { exact: opts.deviceId };
    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ video, audio: false });
    } catch (err) {
      if (over()) return false;
      const problem = problemOf(err);
      this.set({ phase: "error", problem, capturing: false });
      void this.report("camera_error", { reason: problem });
      return false;
    }
    if (over()) {
      for (const t of stream.getTracks()) t.stop();
      return false;
    }
    this.stream = stream;
    const track = stream.getVideoTracks()[0];
    for (const t of stream.getTracks()) {
      t.addEventListener("ended", this.check);
      t.addEventListener("mute", this.check);
      t.addEventListener("unmute", this.check);
    }
    const s = track?.getSettings() ?? {};
    const settings: CameraSettings = {
      width: s.width ?? 0, height: s.height ?? 0, fps: Math.round(s.frameRate ?? 0), facing: s.facingMode ?? "unknown",
    };
    this.timer = setInterval(this.check, 500);
    // it captures from here on: the badge says so before the first picture is on the screen
    this.set({ phase: "live", settings, deviceId: s.deviceId ?? opts.deviceId ?? null, capturing: true });
    const known = this.report("camera_started", { width: settings.width, height: settings.height, fps: settings.fps, facing: settings.facing });
    if (this.video) {
      this.video.srcObject = stream;
      await this.video.play().catch(() => undefined);
    }
    if (!(await known) && !over()) {
      this.stop("refused");
      this.set({ phase: "error", problem: "policy" });
    }
    if (over()) return false;
    void this.listDevices().catch(() => undefined);
    return true;
  }

  /** Attach the display element (the stream is shown only inside the workspace). */
  attach(video: HTMLVideoElement | null): void {
    this.video = video;
    if (video && this.stream) {
      video.srcObject = this.stream;
      void video.play().catch(() => undefined);
    }
  }

  pause(): void {
    if (this.view.phase !== "live" || this.view.paused) return;
    this.set({ paused: true });
    void this.report("camera_paused");
  }

  resume(): void {
    if (this.view.phase !== "live" || !this.view.paused) return;
    this.set({ paused: false });
    void this.report("camera_resumed");
  }

  /** Stop every track immediately. Safe to call at any time. */
  stop(reason = "user"): void {
    this.run++;
    const had = this.stream !== null;
    if (this.timer) clearInterval(this.timer);
    this.timer = null;
    if (this.stream) {
      for (const t of this.stream.getTracks()) {
        t.removeEventListener("ended", this.check);
        t.removeEventListener("mute", this.check);
        t.removeEventListener("unmute", this.check);
        t.stop();
      }
    }
    this.stream = null;
    if (this.video) this.video.srcObject = null;
    this.set({ phase: "off", capturing: false, paused: false, settings: null });
    if (had && reason !== "restart") void this.report("camera_stopped", { reason });
  }

  private lost(): void {
    this.stop("restart");
    this.set({ phase: "error", problem: "disconnected" });
    void this.report("camera_disconnected");
  }

  private onVisibility = (): void => {
    if (this.doc?.visibilityState === "hidden" && (this.stream || this.view.phase === "requesting")) this.stop("page_hidden");
  };

  dispose(): void {
    this.stop("closed");
    this.doc?.removeEventListener("visibilitychange", this.onVisibility);
    this.listeners.clear();
  }
}

/** The page's one camera: the workspace drives it, the shell's indicator reads it. */
export const camera = new CameraController();
