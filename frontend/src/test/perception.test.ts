/**
 * Perception logic (Phase C Day 5). These are unit tests on synthetic landmarks and a fake media stream:
 * they check the rules, the state machine and the privacy guarantees of the code, not that a camera or a
 * detector works (the browser e2e and the HaGRID/COCO evaluations are that evidence).
 */
import { describe, expect, it, vi } from "vitest";
import { ACTIONS, createRegistry, dispatch, DEFAULT_BINDINGS, RegistryError, type Binding } from "../perception/actions";
import { CameraController, problemOf } from "../perception/camera";
import { classify, facing, GestureTracker, LandmarkSmoother, OneEuro, roll, type Gesture, type HandFrame } from "../perception/gestures";
import { analyseHand, buildObservation, handedness, lumaStats, normBox, objectsFrom } from "../perception/observe";
import type { Landmark } from "../perception/types";
import { parseCommand } from "../components/shell/command";

// ---- synthetic hands -------------------------------------------------------------------------------------

type FingerPose = "ext" | "curl";
const P = (x: number, y: number, z = 0): Landmark => ({ x, y, z });

/** A right hand, palm to the camera, fingers up (image y grows downwards), in hand-centred units. */
function hand(pose: { thumb: FingerPose; index: FingerPose; middle: FingerPose; ring: FingerPose; pinky: FingerPose }, pinch = false): Landmark[] {
  const lm: Landmark[] = Array(21).fill(P(0, 0));
  lm[0] = P(0, 0);
  // thumb
  lm[1] = P(-0.12, -0.1);
  lm[2] = P(-0.2, -0.18);
  if (pose.thumb === "ext") {
    lm[3] = P(-0.28, -0.26);
    lm[4] = P(-0.35, -0.33);
  } else {
    lm[3] = P(-0.13, -0.25, 0.05);
    lm[4] = P(-0.06, -0.3, 0.06);
  }
  const bases: [number, number][] = [[-0.15, 1], [-0.05, 5], [0.05, 9], [0.15, 13]].map(([x], i) => [x as number, 5 + 4 * i]);
  const poses = [pose.index, pose.middle, pose.ring, pose.pinky];
  bases.forEach(([x, i], k) => {
    const mcp = P(x, -0.4);
    lm[i] = mcp;
    if (poses[k] === "ext") {
      lm[i + 1] = P(x, -0.55);
      lm[i + 2] = P(x, -0.65);
      lm[i + 3] = P(x, -0.73);
    } else {
      lm[i + 1] = P(x, -0.52);
      lm[i + 2] = P(x, -0.5, 0.08);
      lm[i + 3] = P(x, -0.42, 0.06);
    }
  });
  if (pinch) {
    // thumb tip meets the index tip
    const tip = lm[8]!;
    lm[3] = P(tip.x - 0.08, tip.y + 0.12);
    lm[4] = P(tip.x - 0.01, tip.y + 0.02);
  }
  return lm;
}

const ALL = (p: FingerPose) => ({ thumb: p, index: p, middle: p, ring: p, pinky: p });
const HANDS: Record<Gesture, Landmark[]> = {
  open_palm: hand(ALL("ext")),
  fist: hand(ALL("curl")),
  point: hand({ thumb: "curl", index: "ext", middle: "curl", ring: "curl", pinky: "curl" }),
  two_finger: hand({ thumb: "curl", index: "ext", middle: "ext", ring: "curl", pinky: "curl" }),
  pinch: hand({ thumb: "ext", index: "ext", middle: "ext", ring: "ext", pinky: "ext" }, true),
};

function jitter(lm: Landmark[], amount: number, seed: number): Landmark[] {
  let s = seed;
  const rnd = () => ((s = (s * 16807) % 2147483647) / 2147483647 - 0.5) * 2;
  return lm.map((p) => ({ x: p.x + rnd() * amount, y: p.y + rnd() * amount, z: p.z + rnd() * amount }));
}

describe("gesture classifier", () => {
  for (const g of Object.keys(HANDS) as Gesture[]) {
    it(`recognises ${g}`, () => {
      const c = classify(HANDS[g]);
      expect(c.gesture).toBe(g);
      expect(c.score).toBeGreaterThanOrEqual(0.7);
    });
  }

  it("stays correct under landmark noise of 1% of the hand size", () => {
    let right = 0, total = 0;
    for (const g of Object.keys(HANDS) as Gesture[]) {
      for (let seed = 1; seed <= 40; seed++) {
        total++;
        if (classify(jitter(HANDS[g], 0.01, seed * 7919)).gesture === g) right++;
      }
    }
    expect(right / total).toBeGreaterThan(0.95);
  });

  it("is scale invariant (near and far hands)", () => {
    for (const g of Object.keys(HANDS) as Gesture[]) {
      const far = HANDS[g].map((p) => ({ x: p.x * 0.3, y: p.y * 0.3, z: p.z * 0.3 }));
      expect(classify(far).gesture).toBe(g);
    }
  });

  it("does not invent a gesture for an ambiguous hand", () => {
    const half = hand({ thumb: "ext", index: "ext", middle: "curl", ring: "ext", pinky: "curl" });
    const c = classify(half);
    expect(c.gesture === null || c.score < 0.75).toBe(true);
    expect(classify([]).gesture).toBeNull();
  });

  it("reports finger states", () => {
    const f = classify(HANDS.point).fingers;
    expect(f.index.state).toBe("extended");
    expect(f.middle.state).toBe("curled");
    expect(f.pinky.state).toBe("curled");
  });

  it("estimates roll and palm facing", () => {
    expect(Math.abs(roll(HANDS.open_palm))).toBeLessThan(10); // fingers up
    const tilted = HANDS.open_palm.map((p) => ({ x: p.y * -1, y: p.x, z: p.z })); // fingers pointing right
    expect(Math.abs(Math.abs(roll(tilted)) - 90)).toBeLessThan(10);
    const f = facing(HANDS.open_palm, "right");
    expect(["camera", "away"]).toContain(f);
    expect(facing(HANDS.open_palm, "left")).not.toBe(f);
    expect(facing(HANDS.open_palm, "unknown")).toBe("unknown");
  });
});

describe("smoothing", () => {
  it("One Euro reduces jitter of a still point and follows a moving one", () => {
    const f = new OneEuro();
    let maxDev = 0;
    for (let i = 0; i < 100; i++) {
      const v = f.filter(0.5 + (i % 2 ? 0.01 : -0.01), i * 33);
      if (i > 10) maxDev = Math.max(maxDev, Math.abs(v - 0.5));
    }
    expect(maxDev).toBeLessThan(0.006);
    const g = new OneEuro();
    let v = 0;
    for (let i = 0; i < 30; i++) v = g.filter(i * 0.02, i * 33);
    expect(Math.abs(v - 29 * 0.02)).toBeLessThan(0.025);
  });

  it("smooths all 21 landmarks", () => {
    const s = new LandmarkSmoother();
    const out = s.smooth(HANDS.fist, 0);
    expect(out).toHaveLength(21);
    expect(out[8]).toEqual(HANDS.fist[8]);
  });
});

// ---- tracker -----------------------------------------------------------------------------------------------

const frame = (g: Gesture | null, score = 0.9, palm = { x: 0.5, y: 0.5 }, id = "hand_right"): HandFrame[] =>
  [{ id, gesture: g, score, palm, pinch: palm }];

function run(t: GestureTracker, frames: HandFrame[][], start = 0, step = 33) {
  const events = [];
  for (let i = 0; i < frames.length; i++) events.push(...t.update(frames[i]!, start + i * step));
  return events;
}

describe("gesture tracker", () => {
  it("does nothing while off", () => {
    const t = new GestureTracker();
    expect(run(t, Array(30).fill(frame("fist")))).toEqual([]);
  });

  it("needs k of n frames to confirm, and a held open palm to activate", () => {
    const t = new GestureTracker();
    t.setMode("armed");
    const ev = run(t, Array(3).fill(frame("open_palm")));
    expect(ev.filter((e) => e.type === "confirmed")).toHaveLength(0);
    const more = run(t, Array(40).fill(frame("open_palm")), 100);
    expect(more.find((e) => e.type === "confirmed")).toBeTruthy();
    expect(more.find((e) => e.type === "mode" && e.mode === "active")).toBeTruthy();
    expect(t.mode).toBe("active");
  });

  it("emits no action while armed (a fist held before activation does nothing)", () => {
    const t = new GestureTracker();
    t.setMode("armed");
    const ev = run(t, Array(90).fill(frame("fist")));
    expect(ev.filter((e) => e.type === "hold" || e.type === "drag" || e.type === "swipe")).toEqual([]);
  });

  it("fires a fist hold once, with a cooldown", () => {
    const t = new GestureTracker();
    t.mode = "active";
    const ev = run(t, Array(120).fill(frame("fist")));
    expect(ev.filter((e) => e.type === "hold")).toHaveLength(1);
  });

  it("a fist that drops out briefly, or changes hand id, does not fire again until released", () => {
    const t = new GestureTracker();
    t.mode = "active";
    // 1.3 s fist, 3 lost frames (~100 ms), 1.3 s fist on the other hand id, 3 lost frames, 1.3 s fist
    const seg = (id: string) => Array(40).fill(frame("fist", 0.9, undefined, id)) as HandFrame[][];
    const gap = Array(3).fill(frame(null)) as HandFrame[][];
    const ev = run(t, [...seg("r"), ...gap, ...seg("l"), ...gap, ...seg("r")]);
    expect(ev.filter((e) => e.type === "hold")).toHaveLength(1);
    // released for longer than releaseMs: the next fist hold fires
    const later = run(t, [...Array(25).fill([]), ...seg("r")], 5000);
    expect(later.filter((e) => e.type === "hold")).toHaveLength(1);
  });

  it("flickering single frames never confirm (false activation)", () => {
    const t = new GestureTracker();
    t.mode = "active";
    const gs: (Gesture | null)[] = ["fist", null, "point", null, "pinch", null, "two_finger", null];
    const frames = Array.from({ length: 400 }, (_, i) => frame(gs[i % gs.length]!));
    const ev = run(t, frames);
    expect(ev.filter((e) => e.type !== "released")).toEqual([]);
  });

  it("ignores low-confidence frames", () => {
    const t = new GestureTracker();
    t.mode = "active";
    expect(run(t, Array(60).fill(frame("fist", 0.5)))).toEqual([]);
  });

  it("turns pinch movement into drags", () => {
    const t = new GestureTracker();
    t.mode = "active";
    const frames = Array.from({ length: 20 }, (_, i) => frame("pinch", 0.9, { x: 0.3 + i * 0.01, y: 0.5 }));
    const drags = run(t, frames).filter((e) => e.type === "drag");
    expect(drags.length).toBeGreaterThan(8);
    expect(drags.every((d) => d.type === "drag" && d.dx > 0)).toBe(true);
  });

  it("detects an open-palm swipe and not a slow drift", () => {
    const t = new GestureTracker();
    t.mode = "active";
    const fast = Array.from({ length: 16 }, (_, i) => frame("open_palm", 0.9, { x: 0.2 + i * 0.04, y: 0.5 }));
    expect(run(t, fast).find((e) => e.type === "swipe" && e.direction === "right")).toBeTruthy();
    const u = new GestureTracker();
    u.mode = "active";
    const slow = Array.from({ length: 120 }, (_, i) => frame("open_palm", 0.9, { x: 0.2 + i * 0.004, y: 0.5 }));
    expect(run(u, slow).find((e) => e.type === "swipe")).toBeUndefined();
  });

  it("releases on tracking loss and falls back to armed when idle", () => {
    const t = new GestureTracker();
    t.mode = "active";
    run(t, Array(10).fill(frame("fist")));
    const lost = t.update([], 400);
    expect(lost.find((e) => e.type === "released")).toBeTruthy();
    const idle = t.update([], 400 + t.opts.idleMs + 1);
    expect(idle.find((e) => e.type === "mode" && e.mode === "armed")).toBeTruthy();
  });

  it("measures the false-activation rate on random noise as zero", () => {
    const t = new GestureTracker();
    t.setMode("armed");
    const gs: (Gesture | null)[] = ["open_palm", "fist", "pinch", "point", "two_finger", null];
    let s = 12345;
    const rnd = () => (s = (s * 16807) % 2147483647) / 2147483647;
    const frames = Array.from({ length: 3000 }, () => frame(gs[Math.floor(rnd() * gs.length)]!, 0.5 + rnd() * 0.5));
    const ev = run(t, frames);
    expect(ev.filter((e) => e.type === "mode")).toEqual([]);
  });
});

// ---- action registry ---------------------------------------------------------------------------------------

describe("gesture action registry", () => {
  it("has only non-sensitive view actions", () => {
    expect(Object.values(ACTIONS).every((a) => a.sensitive === false)).toBe(true);
    expect(Object.keys(ACTIONS).sort()).toEqual([
      "model.play_pause", "model.reset", "model.rotate", "model.select_next", "model.zoom", "workspace.open_modeling",
    ]);
  });

  it("refuses unknown or duplicated bindings", () => {
    expect(() => createRegistry([{ on: "hold:fist", action: "guardian.approve" as never }])).toThrow(RegistryError);
    expect(() => createRegistry([{ on: "hold:fist", action: "system.exec" as never }])).toThrow(/unknown action/);
    const dup: Binding[] = [{ on: "hold:fist", action: "model.reset" }, { on: "hold:fist", action: "model.play_pause" }];
    expect(() => createRegistry(dup)).toThrow(/twice/);
  });

  it("maps events to the default actions and dispatches them", () => {
    const reg = createRegistry();
    expect(reg.bindings).toHaveLength(DEFAULT_BINDINGS.length);
    const rotate = vi.fn(), toggle = vi.fn(), open = vi.fn();
    const h = { "model.rotate": rotate, "model.play_pause": toggle, "workspace.open_modeling": open };
    expect(dispatch(reg, { type: "drag", gesture: "pinch", hand: "r", dx: 0.1, dy: 0 }, h, 1)?.action).toBe("model.rotate");
    expect(rotate).toHaveBeenCalledWith(0.1, 0);
    expect(dispatch(reg, { type: "hold", gesture: "fist", hand: "r", ms: 1000 }, h, 2)?.action).toBe("model.play_pause");
    expect(toggle).toHaveBeenCalledOnce();
    expect(dispatch(reg, { type: "confirmed", gesture: "fist", hand: "r" }, h, 3)).toBeNull();
    expect(dispatch(reg, { type: "swipe", direction: "left", hand: "r" }, h, 4)).toBeNull(); // no handler given
    expect(dispatch(reg, { type: "hold", gesture: "point", hand: "r", ms: 1000 }, h, 5)?.action).toBe("workspace.open_modeling");
    expect(Object.isFrozen(reg.bindings)).toBe(true);
  });
});

// ---- camera controller ---------------------------------------------------------------------------------------

class FakeTrack extends EventTarget {
  readyState: "live" | "ended" = "live";
  stopped = false;
  stop() {
    this.readyState = "ended";
    this.stopped = true;
  }
  getSettings() {
    return { width: 640, height: 480, frameRate: 30, facingMode: "user", deviceId: "dev1" };
  }
}

function fakeMedia(fail?: string) {
  Object.defineProperty(window, "isSecureContext", { configurable: true, value: true });
  const track = new FakeTrack();
  const stream = { getTracks: () => [track], getVideoTracks: () => [track] } as unknown as MediaStream;
  const getUserMedia = vi.fn(async (c: MediaStreamConstraints) => {
    if (fail) throw new DOMException("x", fail);
    expect(c.audio).toBe(false);
    return stream;
  });
  Object.defineProperty(navigator, "mediaDevices", {
    configurable: true,
    value: { getUserMedia, enumerateDevices: vi.fn(async () => [{ kind: "videoinput", deviceId: "dev1", label: "" }]) },
  });
  return { track, getUserMedia };
}

describe("camera controller", () => {
  it("is off by default and refuses to start without consent", async () => {
    const { getUserMedia } = fakeMedia();
    const report = vi.fn();
    const c = new CameraController(report, document);
    expect(c.state).toMatchObject({ phase: "off", capturing: false, consent: false });
    await expect(c.start()).rejects.toThrow(/consent/);
    expect(getUserMedia).not.toHaveBeenCalled();
    expect(report).not.toHaveBeenCalled();
    c.dispose();
  });

  it("starts after consent, reports it, and stop ends every track at once", async () => {
    const { track } = fakeMedia();
    const report = vi.fn();
    const c = new CameraController(report, document);
    c.grantConsent();
    expect(await c.start()).toBe(true);
    expect(c.state).toMatchObject({ phase: "live", capturing: true });
    expect(report.mock.calls.map((x) => x[0])).toEqual(["consent_granted", "camera_started"]);
    // no device name is reported
    expect(JSON.stringify(report.mock.calls)).not.toMatch(/label|dev1/);
    c.stop();
    expect(track.stopped).toBe(true);
    expect(c.state).toMatchObject({ phase: "off", capturing: false });
    expect(report.mock.calls.at(-1)?.[0]).toBe("camera_stopped");
    c.dispose();
  });

  it("pause keeps saying the camera is on (the tracks are still live)", async () => {
    fakeMedia();
    const c = new CameraController(vi.fn(), document);
    c.grantConsent();
    await c.start();
    c.pause();
    expect(c.state).toMatchObject({ capturing: true, paused: true });
    c.resume();
    expect(c.state.paused).toBe(false);
    c.dispose();
  });

  it("derives the indicator from the tracks: an ended track means not capturing", async () => {
    const { track } = fakeMedia();
    const report = vi.fn();
    const c = new CameraController(report, document);
    c.grantConsent();
    await c.start();
    track.readyState = "ended";
    track.dispatchEvent(new Event("ended"));
    expect(c.state).toMatchObject({ capturing: false, phase: "error", problem: "disconnected" });
    expect(report.mock.calls.map((x) => x[0])).toContain("camera_disconnected");
    c.dispose();
  });

  it("stops when the page is hidden (no background capture)", async () => {
    const { track } = fakeMedia();
    const c = new CameraController(vi.fn(), document);
    c.grantConsent();
    await c.start();
    Object.defineProperty(document, "visibilityState", { configurable: true, value: "hidden" });
    document.dispatchEvent(new Event("visibilitychange"));
    expect(track.stopped).toBe(true);
    expect(c.state.capturing).toBe(false);
    Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" });
    c.dispose();
  });

  it("reports a denied permission honestly", async () => {
    fakeMedia("NotAllowedError");
    const report = vi.fn();
    const c = new CameraController(report, document);
    c.grantConsent();
    expect(await c.start()).toBe(false);
    expect(c.state).toMatchObject({ phase: "error", problem: "denied", capturing: false });
    expect(report).toHaveBeenLastCalledWith("camera_error", { reason: "denied" });
    expect(problemOf(new DOMException("x", "NotFoundError"))).toBe("no_device");
    expect(problemOf(new DOMException("x", "NotReadableError"))).toBe("in_use");
    c.dispose();
  });

  /** A browser that answers the question for the camera when the test says so. */
  function slowMedia() {
    fakeMedia();
    const answers: { track: FakeTrack; yes: () => void }[] = [];
    Object.defineProperty(navigator, "mediaDevices", {
      configurable: true,
      value: {
        enumerateDevices: async () => [],
        getUserMedia: () => new Promise((done) => {
          const track = new FakeTrack();
          answers.push({ track, yes: () => done({ getTracks: () => [track], getVideoTracks: () => [track] }) });
        }),
      },
    });
    return answers;
  }
  const turn = () => new Promise((r) => setTimeout(r, 0));

  it.each(["closed", "hidden"])("a stop while the browser still asks holds (%s)", async (how) => {
    const answers = slowMedia(), report = vi.fn();
    const c = new CameraController(report, document);
    c.grantConsent();
    const started = c.start();
    await turn();
    if (how === "closed") c.stop("closed");
    else {
      Object.defineProperty(document, "visibilityState", { configurable: true, value: "hidden" });
      document.dispatchEvent(new Event("visibilitychange"));
      Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" });
    }
    answers[0]!.yes();
    expect(await started).toBe(false);
    expect(answers[0]!.track.stopped).toBe(true);
    expect(c.state).toMatchObject({ phase: "off", capturing: false });
    expect(report.mock.calls.map((x) => x[0])).toEqual(["consent_granted"]);
    c.dispose();
  });

  it("two starts leave one camera, and stop ends it", async () => {
    const answers = slowMedia();
    const c = new CameraController(vi.fn(), document);
    c.grantConsent();
    const one = c.start();
    await turn();
    const two = c.start();
    await turn();
    answers[1]!.yes();
    expect(await two).toBe(true);
    answers[0]!.yes();
    expect(await one).toBe(false);
    expect(answers.map((x) => x.track.stopped)).toEqual([true, false]);
    expect(c.state.capturing).toBe(true);
    c.stop();
    expect(answers[1]!.track.stopped).toBe(true);
    c.dispose();
  });

  it("a stop before the first picture is not undone by it", async () => {
    const { track } = fakeMedia(), report = vi.fn();
    const c = new CameraController(report, document);
    let play = () => {};
    c.attach({ srcObject: null, play: () => new Promise<void>((r) => (play = r)) } as unknown as HTMLVideoElement);
    c.grantConsent();
    const started = c.start();
    await turn();
    expect(c.state.capturing).toBe(true); // the badge does not wait for the first picture
    c.stop();
    play();
    expect(await started).toBe(false);
    expect(track.stopped).toBe(true);
    expect(c.state).toMatchObject({ phase: "off", capturing: false });
    expect(report.mock.calls.map((x) => x[0])).toEqual(["consent_granted", "camera_started", "camera_stopped"]);
    c.dispose();
  });

  it.each(["consent_granted", "camera_started"])("the camera does not run when the gateway refuses (%s)", async (which) => {
    const { track, getUserMedia } = fakeMedia();
    const c = new CameraController(async (type) => { if (type === which) throw new Error("403"); }, document);
    c.grantConsent();
    expect(await c.start()).toBe(false);
    expect(getUserMedia).toHaveBeenCalledTimes(which === "consent_granted" ? 0 : 1);
    expect(track.stopped).toBe(which === "camera_started");
    expect(c.state).toMatchObject({ phase: "error", problem: "policy", capturing: false });
    c.dispose();
  });

  it("withdrawing consent stops the camera", async () => {
    const { track } = fakeMedia();
    const c = new CameraController(vi.fn(), document);
    c.grantConsent();
    await c.start();
    c.revokeConsent();
    expect(track.stopped).toBe(true);
    expect(c.state).toMatchObject({ consent: false, capturing: false });
    c.dispose();
  });
});

// ---- observations ----------------------------------------------------------------------------------------------

describe("observation building", () => {
  it("normalises and mirrors boxes", () => {
    expect(normBox({ x: 0, y: 0, w: 320, h: 240 }, 640, 480, false)).toEqual({ x: 0, y: 0, w: 0.5, h: 0.5 });
    expect(normBox({ x: 0, y: 0, w: 320, h: 240 }, 640, 480, true)).toEqual({ x: 0.5, y: 0, w: 0.5, h: 0.5 });
    expect(normBox({ x: -50, y: 400, w: 100, h: 200 }, 640, 480, false)).toEqual({ x: 0, y: 0.8333, w: 0.0781, h: 0.1667 });
    expect(normBox({ x: 700, y: 0, w: 10, h: 10 }, 640, 480, false)).toBeNull();
  });

  it("corrects MediaPipe handedness for an unmirrored input", () => {
    expect(handedness("Left", false)).toBe("right");
    expect(handedness("Right", true)).toBe("right");
    expect(handedness("?", false)).toBe("unknown");
  });

  it("builds a schema-shaped observation with no pixels", () => {
    const objs = objectsFrom([{ label: "cup", score: 0.876, x: 100, y: 100, w: 50, h: 60 }], 640, 480, true, "efficientdet_lite0");
    const h = analyseHand({ landmarks: HANDS.open_palm.map((p) => ({ x: 0.5 + p.x * 0.3, y: 0.8 + p.y * 0.5, z: p.z })), world: HANDS.open_palm, label: "Left", score: 0.95 }, 0, true);
    const o = buildObservation({
      requestId: "pr_1", width: 640, height: 480, mirrored: true, objects: objs, hands: [h.observation], text: [],
      models: [], threshold: 0.4, timings: { objects: 101.234 }, quality: { brightness: 0.5, contrast: 0.3, frames: 3 },
      at: new Date("2026-12-13T10:00:00Z"),
    });
    expect(o.schema).toBe("perception.observation.v1");
    expect(o.processing).toBe("local_browser");
    expect(o.objects[0]).toMatchObject({ id: "o1", label: "cup", score: 0.876 });
    expect(o.hands[0]).toMatchObject({ id: "hand_right", handedness: "right", gesture: "open_palm" });
    expect(o.timings_ms.objects).toBe(101.2);
    const json = JSON.stringify(o);
    expect(json).not.toMatch(/data:image|base64|ImageData|pixels/);
    expect(Object.keys(o).sort()).toEqual(["detector_threshold", "frame", "hands", "models", "objects", "processing", "quality", "request_id", "schema", "text", "timings_ms"]);
  });

  it("measures brightness and contrast from a tiny buffer", () => {
    const grey = new Uint8ClampedArray(4 * 4).fill(128);
    expect(lumaStats(grey).brightness).toBeCloseTo(0.502, 2);
    expect(lumaStats(grey).contrast).toBe(0);
  });
});

describe("command bar", () => {
  it("opens the spatial workspace by name, never 'the camera'", () => {
    expect(parseCommand("Vector, open spatial intelligence")).toEqual({ kind: "spatial" });
    expect(parseCommand("افتح الذكاء المكاني")).toEqual({ kind: "spatial" });
    expect(parseCommand("open camera")).toBeNull();
    expect(parseCommand("افتح الكاميرا")).toBeNull();
  });
});

describe("third-party telemetry", () => {
  it("the MediaPipe usage logger is found exactly once and disabled by the build", async () => {
    const { MEDIAPIPE_LOGGER } = await import("../perception/telemetry");
    const { readFileSync } = await import("node:fs");
    const { createRequire } = await import("node:module");
    const req = createRequire(import.meta.url);
    const code = readFileSync(req.resolve("@mediapipe/tasks-vision"), "utf8");
    expect(code).toContain("odml.pa.googleapis.com");
    let out = code;
    for (const [from, to] of MEDIAPIPE_LOGGER) {
      expect(out.split(from).length).toBe(2);
      out = out.replace(from, to);
    }
    expect(out).not.toContain("setInterval(()=>{this.flush()},6e4)");
  });
});
