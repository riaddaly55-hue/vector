/**
 * The motion controller: one state and one event bus for all motion in the interface
 * (docs/design/vector-motion-system.md §2). Components report what the system is doing (`emit`); the
 * controller turns that into the Orb's activity, impulses and quality, and tells subscribers, so no component
 * runs an animation system of its own. The Orb looks the same whatever the system does: only its movement,
 * light and response intensity change.
 *
 * Privacy: a wake from the voice path, and live voice input, are accepted only while the microphone is on and
 * visibly indicated (`setMicIndicator`, owned by the future voice module); camera activity only while the
 * camera indicator is shown (`setCameraIndicator`). So the Orb can never react to a sensor the user cannot see
 * is on. Nothing here ever asks for the microphone or camera.
 */
import {
  adaptStart, adaptTier, approach, burstHold, CYCLE, IDLE_ACTIVITY, IMPULSE_LIFE, initialAutoTier, orbUniforms,
  stateActivity, TIERS, WAKE_PULSE_DELAY,
  type Activity, type AdaptState, type Impulse, type ImpulseKind, type OrbUniforms, type QualityTier,
} from "../orb/motion";
import type { CoreState } from "../orb/states";

export type WakeSource = "keyboard" | "pointer" | "voice" | "command" | "test";
export type TierSetting = "auto" | QualityTier;
export type View = "home" | "workspaces";

export type MotionEvent =
  | { type: "wake"; source: WakeSource }
  /** a sequence finished and the interface is at rest (wake stage 5) */
  | { type: "ready" }
  /** a wake or command while the interface is already open: the Orb answers, nothing else moves */
  | { type: "acknowledge" }
  | { type: "home" }
  | { type: "workspace.open"; id: string }
  | { type: "workspace.close"; id: string }
  /** the Core's own state (status, conversation lifecycle) */
  | { type: "activity"; state: CoreState }
  | { type: "voice.input"; active: boolean; level?: number }
  | { type: "speech.output"; active: boolean; level?: number }
  | { type: "research"; active: boolean }
  | { type: "task"; active: boolean }
  | { type: "camera"; active: boolean }
  | { type: "gesture"; name: string }
  | { type: "notification"; level?: "info" | "warn" }
  | { type: "verification"; ok: boolean }
  | { type: "error"; message?: string };

export interface MotionSnapshot {
  /** what the Orb shows: the Core's state, with live voice, speech and work layered over it */
  state: CoreState;
  view: View;
  /**
   * Wake sequence stage (docs/design/vector-motion-system.md §5): 1 recognition, 2 awakening pulse, 3 panels
   * emerge, 4 staggered reveal of their contents, 5 settling until `ready`; 0 = at rest.
   */
  stage: number;
  reduced: boolean;
  tier: QualityTier;
  setting: TierSetting;
  micIndicator: boolean;
  cameraIndicator: boolean;
}

type Listener = (e: MotionEvent, s: MotionSnapshot) => void;

const LOG_MAX = 200;

const prefersReduced = () =>
  typeof window !== "undefined" && (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false);

const autoStart = () => {
  const nav = typeof navigator === "undefined" ? undefined : (navigator as Navigator & { deviceMemory?: number });
  return initialAutoTier(nav?.hardwareConcurrency, nav?.deviceMemory);
};

export class MotionController {
  private listeners = new Set<Listener>();
  private base: CoreState = "idle";
  private live = { voice: false, speech: false, research: false, task: false };
  private level = { voice: 0, speech: 0 };
  private impulses: Impulse[] = [];
  private act: Activity = { ...IDLE_ACTIVITY };
  /** the idle cycle's integrated phase, in cycles */
  private cycle = 0;
  private lastT: number | null = null;
  private origin: number | null = null;
  private adapt: AdaptState;
  private setting: TierSetting = "auto";
  private reducedPref = prefersReduced();
  private mic = false;
  private cam = false;
  private viewState: View = "home";
  /** the wake sequence in progress: wake time and when its panels, contents and end arrive (ms, absolute) */
  private seq: { at: number; panels: number; members: number; end: number } | null = null;
  /** recent events with their motion time, for QA and tests */
  readonly log: { t: number; e: MotionEvent }[] = [];

  constructor() {
    this.adapt = adaptStart(autoStart(), 0);
    if (typeof window !== "undefined" && window.matchMedia) {
      const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
      const on = () => {
        this.reducedPref = mq.matches;
        this.notify({ type: "ready" });
      };
      mq.addEventListener?.("change", on);
    }
  }

  // ---- state ------------------------------------------------------------------------------------------

  /** The state the Orb expresses. Error and alert from the Core win; live voice, speech and work come next. */
  get state(): CoreState {
    if (this.base === "error" || this.base === "alert") return this.base;
    if (this.live.speech) return "responding";
    if (this.live.voice) return "listening";
    if (this.live.task) return "executing";
    if (this.live.research && this.base === "idle") return "processing";
    return this.base;
  }

  get reduced(): boolean {
    return this.reducedPref;
  }

  /** The tier in force: reduced motion and the owner's "static" choice draw the still art. */
  get tier(): QualityTier {
    if (this.reducedPref) return "static";
    return this.setting === "auto" ? this.adapt.tier : this.setting;
  }

  snapshot(): MotionSnapshot {
    return {
      state: this.state,
      view: this.viewState,
      stage: this.stageAt(),
      reduced: this.reducedPref,
      tier: this.tier,
      setting: this.setting,
      micIndicator: this.mic,
      cameraIndicator: this.cam,
    };
  }

  setTierSetting(s: TierSetting) {
    if (s === this.setting) return;
    this.setting = s;
    this.notify({ type: "ready" });
  }

  /** For tests and the QA harness: force the reduced-motion preference. */
  setReduced(v: boolean) {
    this.reducedPref = v;
    this.notify({ type: "ready" });
  }

  setView(v: View) {
    this.viewState = v;
  }

  /**
   * The interface reports when the wake's entrance will place its panels and their contents (ms from now) and
   * when it settles, so the stage can be read at any moment.
   */
  sequence(panelsIn: number, membersIn: number, endIn: number, nowMs = now()) {
    if (!this.seq) return;
    this.seq.panels = nowMs + panelsIn;
    this.seq.members = nowMs + membersIn;
    this.seq.end = nowMs + endIn;
  }

  /** The wake stage at `nowMs` (0 when no sequence is running). */
  stageAt(nowMs = now()): number {
    const s = this.seq;
    if (!s) return 0;
    const dt = nowMs - s.at;
    if (dt < WAKE_PULSE_DELAY * 1000) return 1;
    if (nowMs < s.panels) return 2;
    if (nowMs < s.members) return 3;
    if (nowMs < s.end) return 4;
    return 5;
  }

  /**
   * The voice module (Day 3-4) reports here whether the microphone is on and its indicator is shown. Until
   * it does, no wake can come from the voice path.
   */
  setMicIndicator(on: boolean) {
    this.mic = on;
    if (!on && this.live.voice) this.emit({ type: "voice.input", active: false });
  }

  /** The perception module reports whether the camera is on and its indicator is shown (none does yet). */
  setCameraIndicator(on: boolean) {
    this.cam = on;
  }

  // ---- events -----------------------------------------------------------------------------------------

  subscribe(fn: Listener): () => void {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  }

  /**
   * Reports an event. Returns false when it was refused: a voice wake or live voice input without a visible
   * microphone, or camera activity without a visible camera indicator.
   */
  emit(e: MotionEvent, nowMs = now()): boolean {
    if (!this.mic && ((e.type === "wake" && e.source === "voice") || (e.type === "voice.input" && e.active))) return false;
    if (!this.cam && e.type === "camera" && e.active) return false;
    const t = this.motionTime(nowMs);
    const push = (kind: ImpulseKind, strength: number) => this.impulses.push({ kind, at: t, strength });
    switch (e.type) {
      case "wake":
        push("wake", 1);
        this.seq = { at: nowMs, panels: Infinity, members: Infinity, end: Infinity };
        break;
      case "ready":
        this.seq = null;
        break;
      case "acknowledge":
        push("pulse", 0.6);
        break;
      case "home":
        push("pulse", 0.5);
        this.seq = null;
        break;
      case "workspace.open":
        push("pulse", 0.7);
        break;
      case "workspace.close":
        push("pulse", 0.4);
        break;
      case "activity": {
        const was = this.state;
        this.base = e.state;
        const is = this.state;
        if (is !== was) {
          if (is === "alert") push("burst", 1);
          else if (is === "error") push("dim", 1);
          else if (is === "failure") push("dim", 0.6);
          else if (is === "success") push("burst", 0.6);
          else if (is === "awaiting_approval") push("pulse", 0.5);
          else if (is === "verifying") push("pulse", 0.4);
          else if (is === "planning" && was === "idle") push("pulse", 0.8);
          else if ((is === "thinking" || is === "processing") && was === "idle") push("pulse", 0.8);
          else if (is === "responding") push("burst", 0.5);
        }
        break;
      }
      case "voice.input":
        if (e.active && !this.live.voice) push("pulse", 0.5);
        this.live.voice = e.active;
        this.level.voice = e.active ? clamp01(e.level ?? 0) : 0;
        break;
      case "speech.output":
        if (e.active && !this.live.speech) push("burst", 0.6); // speech starts (spec §8 "responding")
        this.live.speech = e.active;
        this.level.speech = e.active ? clamp01(e.level ?? 0) : 0;
        break;
      case "research":
        if (e.active && !this.live.research) push("pulse", 0.6);
        this.live.research = e.active;
        break;
      case "task":
        if (e.active && !this.live.task) push("pulse", 0.6);
        this.live.task = e.active;
        break;
      case "camera":
        push("pulse", 0.3);
        break;
      case "gesture":
        push("pulse", 0.4);
        break;
      case "notification":
        push("pulse", e.level === "warn" ? 0.8 : 0.6);
        break;
      case "verification":
        push(e.ok ? "pulse" : "burst", e.ok ? 0.6 : 0.5);
        break;
      case "error":
        push("dim", 1);
        break;
    }
    this.log.push({ t, e });
    if (this.log.length > LOG_MAX) this.log.splice(0, this.log.length - LOG_MAX);
    this.notify(e);
    return true;
  }

  private notify(e: MotionEvent) {
    const s = this.snapshot();
    for (const fn of [...this.listeners]) fn(e, s);
  }

  // ---- the Orb's clock --------------------------------------------------------------------------------

  /** Seconds of motion time at `nowMs` (0 before the Orb's loop has started). */
  motionTime(nowMs = now()): number {
    return this.origin === null ? 0 : Math.max(0, (nowMs - this.origin) / 1000);
  }

  /** The Orb's loop starts (or restarts after the page was hidden): motion time 0 is its first frame. */
  start(nowMs: number) {
    if (this.origin === null) {
      this.origin = nowMs;
      this.lastT = 0;
      this.adapt = adaptStart(this.adapt.tier, nowMs);
    }
  }

  /** The page was hidden: time stops for the Orb, so nothing jumps when it is shown again. */
  pause(nowMs: number) {
    if (this.origin === null || this.lastT === null) return;
    this.pausedAt = nowMs;
  }

  resume(nowMs: number) {
    if (this.origin === null || this.pausedAt === null) return;
    this.origin += nowMs - this.pausedAt;
    this.pausedAt = null;
  }

  private pausedAt: number | null = null;

  /** Advances the Orb's motion to `nowMs` and returns its shader parameters. */
  sample(nowMs: number): OrbUniforms {
    const t = this.motionTime(nowMs);
    const dt = this.lastT === null ? 0 : Math.max(0, Math.min(0.1, t - this.lastT));
    const level = this.live.speech ? this.level.speech : this.level.voice;
    this.act = approach(this.act, stateActivity(this.state, level), dt);
    // the idle cycle's clock: the state sets its speed, never the distance anything moves; a burst holds it,
    // so that a burst has the same shape whenever it comes and the cycle resumes where it was
    this.cycle += (dt * this.act.flow * (1 - burstHold(this.impulses, t - dt / 2))) / CYCLE.period;
    this.impulses = this.impulses.filter((i) => t - i.at < IMPULSE_LIFE[i.kind]);
    this.lastT = t;
    return orbUniforms({ t, cycle: this.cycle, activity: this.act, impulses: this.impulses, tier: this.tier });
  }

  /** Feeds a drawn frame's interval to the "auto" tier; returns the tier for the next frame. */
  frame(intervalMs: number, nowMs: number): QualityTier {
    if (this.setting === "auto" && !this.reducedPref && intervalMs > 0) {
      const before = this.adapt.tier;
      this.adapt = adaptTier(this.adapt, intervalMs, nowMs);
      if (this.adapt.tier !== before) this.notify({ type: "ready" });
    }
    return this.tier;
  }

  /** Target frame interval of the tier in force, ms (0 = no loop). */
  get frameInterval(): number {
    const fps = TIERS[this.tier].fps;
    return fps ? 1000 / fps : 0;
  }

  /** Back to the initial state (tests). */
  reset() {
    this.base = "idle";
    this.live = { voice: false, speech: false, research: false, task: false };
    this.level = { voice: 0, speech: 0 };
    this.impulses = [];
    this.act = { ...IDLE_ACTIVITY };
    this.cycle = 0;
    this.lastT = null;
    this.origin = null;
    this.pausedAt = null;
    this.setting = "auto";
    this.reducedPref = prefersReduced();
    this.adapt = adaptStart(autoStart(), 0);
    this.mic = false;
    this.cam = false;
    this.viewState = "home";
    this.seq = null;
    this.log.length = 0;
  }

  /** Active impulses (QA introspection). */
  get activeImpulses(): readonly Impulse[] {
    return this.impulses;
  }
}

const clamp01 = (v: number) => Math.max(0, Math.min(1, Number.isFinite(v) ? v : 0));
const now = () => (typeof performance === "undefined" ? Date.now() : performance.now());

/** The one controller of the app. */
export const motion = new MotionController();
