/**
 * The hologram view (Directive #5 item G): the open design as light, over the owner's camera, moved by hands.
 *
 * Privacy: the camera starts only from the "Allow and start" button here, the application's badge
 * says what the camera is really doing, and stop, close and leaving the tab end them at once. Pictures stay in this page
 * (a worker thread reads them); consent, camera state and the kind of gesture used go to Guardian's log.
 */
import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { useI18n } from "../i18n/I18n";
import type { MessageKey } from "../i18n/messages";
import { perceptionApi } from "../perception/api";
import { camera } from "../perception/camera";
import { at, LandmarkSmoother, type Gesture, type GestureMode } from "../perception/gestures";
import { analyseHand } from "../perception/observe";
import { clampAngles, linkMatrices } from "../render3d/kinematics";
import { duration, sample } from "../studio/motion";
import type { DesignResult } from "../studio/StudioWorkspace";
import { HoloGestures, type HoloCommand, type HoloHand } from "./gestures";
import { HandTracker, type Tracked } from "./handTracker";
import { HoloScene } from "./HoloScene";
import "./holo.css";

export interface HoloStageProps {
  glb: ArrayBuffer;
  /** node of the file → link of the design */
  linkOf: ReadonlyMap<string, string>;
  result: DesignResult;
  angles: Record<string, number>;
  onClose: () => void;
}

const BONES: [number, number][] = [
  [0, 1], [1, 2], [2, 3], [3, 4], [0, 5], [5, 6], [6, 7], [7, 8], [5, 9], [9, 10], [10, 11], [11, 12],
  [9, 13], [13, 14], [14, 15], [15, 16], [13, 17], [0, 17], [17, 18], [18, 19], [19, 20],
];
const HELP: [string, Gesture | "pair" | "right" | "left" | "release"][] = [
  ["g.open_palm", "open_palm"], ["g.pinch", "pinch"], ["g.pinch2", "pair"], ["g.fist", "fist"],
  ["g.two_finger", "two_finger"], ["g.point", "point"], ["g.right", "right"], ["g.left", "left"], ["g.release", "release"],
];
const cssVar = (name: string, fallback: string) => getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;
const quantile = (xs: number[], q: number) => [...xs].sort((a, b) => a - b)[Math.min(xs.length - 1, Math.floor(xs.length * q))] ?? 0;

export default function HoloStage({ glb, linkOf, result, angles, onClose }: HoloStageProps) {
  const { t, lang } = useI18n();
  const tr = useCallback((k: string) => t(`studio.holo.${k}` as MessageKey), [t]);
  const cam = useSyncExternalStore(camera.subscribe, camera.getSnapshot);
  const box = useRef<HTMLDivElement>(null);
  const video = useRef<HTMLVideoElement>(null);
  const canvas = useRef<HTMLDivElement>(null);
  const overlay = useRef<HTMLCanvasElement>(null);
  const scene = useRef<HoloScene | null>(null);
  const tracker = useRef<HandTracker | null>(null);
  const hands = useRef(new HoloGestures());
  const smooth = useRef(new Map<string, LandmarkSmoother>());
  const scrub = useRef(0);
  const [broken, setBroken] = useState(false);
  const [asking, setAsking] = useState(true);
  const [mode, setMode] = useState<GestureMode>("off");
  const [lit, setLit] = useState<string[]>([]);
  const [part, setPart] = useState<string | null>(null);
  const [trackerState, setTrackerState] = useState<"off" | "starting" | "ready" | "failed">("off");
  const [meter, setMeter] = useState<{ fps: number; p50: number; p95: number; seen: boolean }>({ fps: 0, p50: 0, p95: 0, seen: false });
  const log = useRef<{ times: number[]; delays: number[]; shownAt: number; read: number; drew: number; hands: number; said: Map<string, number> }>({ times: [], delays: [], shownAt: 0, read: 0, drew: 0, hands: 0, said: new Map() });
  const stillWanted = useRef(typeof matchMedia !== "undefined" && matchMedia("(prefers-reduced-motion: reduce)").matches);

  /** consent given here is for the hologram only: another view asks again */
  const lent = useRef(false);
  const close = useCallback(() => {
    camera.stop("closed");
    if (lent.current) camera.revokeConsent();
    lent.current = false;
    onClose();
  }, [onClose]);

  const poseAt = useCallback((a: Record<string, number>) => linkMatrices(result.links, result.joints, clampAngles(result.joints, result.coupled_limits, a), result.struts, result.feet), [result]);

  // the picture of the camera covers the stage; hands are given in shares of that picture
  const frame = useCallback(() => {
    const b = box.current!;
    const w = b.clientWidth, h = b.clientHeight;
    const v = video.current;
    const a = v?.videoWidth ? v.videoWidth / v.videoHeight : w / h;
    const cw = Math.max(w, h * a), ch = cw / a;
    return { w, h, cw, ch, x: (w - cw) / 2, y: (h - ch) / 2 };
  }, []);

  // ---- the hologram, with or without a camera
  useEffect(() => {
    const s = new HoloScene(canvas.current!);
    scene.current = s;
    const fit = () => {
      const b = box.current;
      if (!b) return;
      // no wider than full HD: the glow is soft and the picture has to be quick
      const k = Math.min(1, (s.software ? 960 : 1920) / Math.max(1, b.clientWidth));
      s.size(Math.max(1, Math.round(b.clientWidth * k)), Math.max(1, Math.round(b.clientHeight * k)));
      overlay.current!.width = b.clientWidth;
      overlay.current!.height = b.clientHeight;
    };
    const ro = new ResizeObserver(fit);
    ro.observe(box.current!);
    fit();
    s.load(glb, linkOf, poseAt(angles)).then(() => box.current?.setAttribute("data-triangles", String(s.triangles)), () => scene.current === s && setBroken(true));
    let raf = 0, last = performance.now();
    const loop = (now: number) => {
      raf = requestAnimationFrame(loop);
      // a picture was drawn for a hand a moment ago: the slow movements can wait
      if (now - Math.max(last, log.current.shownAt) < (s.software && tracker.current ? 120 : 30)) return;
      s.draw(Math.min(0.1, (now - last) / 1000), stillWanted.current);
      last = now;
    };
    raf = requestAnimationFrame(loop);
    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
      s.dispose();
      scene.current = null;
    };
  }, [glb, linkOf, angles, poseAt]);

  const run = useCallback((c: HoloCommand, now: number) => {
    const s = scene.current;
    if (!s) return;
    switch (c.type) {
      case "mode":
        setMode(c.mode);
        void perceptionApi.event("gesture_mode_changed", { mode: c.mode }).catch(() => undefined);
        return;
      case "turn": s.turn(c.dx, c.dy); break;
      case "scale": s.scale(c.factor, c.roll); break;
      case "carry": {
        const f = frame(); // the picture is cut at the sides or above and below
        s.carry((c.dx * f.cw) / f.w, (c.dy * f.ch) / f.h);
        break;
      }
      case "scrub": {
        const keys = (result.motions?.[0]?.keys ?? []).map((k) => ({ ...k, explode: 0 }));
        if (keys.length < 2) return;
        const all = duration(keys);
        scrub.current = Math.min(all, Math.max(0, scrub.current + c.dx * 1.6 * all));
        s.pose(poseAt(sample(keys, scrub.current).angles));
        break;
      }
      case "select": {
        const f = frame();
        setPart(s.select((f.x + c.x * f.cw) / f.w, (f.y + c.y * f.ch) / f.h));
        break;
      }
      case "explode": s.explode(); break;
      case "reset":
        s.reset();
        scrub.current = 0;
        setPart(null);
        s.pose(poseAt(angles));
    }
    // one line in the log per use, not per picture
    const said = log.current.said;
    if (now - (said.get(c.type) ?? -Infinity) > 1500) void perceptionApi.event("gesture_action", { action: `holo.${c.type}` }).catch(() => undefined);
    said.set(c.type, now);
  }, [angles, frame, poseAt, result.motions]);

  const drawHands = useCallback((list: { points: { x: number; y: number }[]; held: boolean }[]) => {
    const g = overlay.current?.getContext("2d");
    if (!g) return;
    const f = frame();
    g.clearRect(0, 0, f.w, f.h);
    const px = (p: { x: number; y: number }): [number, number] => [f.x + p.x * f.cw, f.y + p.y * f.ch];
    for (const h of list) {
      const path = new Path2D();
      for (const [a, b] of BONES) {
        path.moveTo(...px(h.points[a]!));
        path.lineTo(...px(h.points[b]!));
      }
      g.lineCap = "round";
      g.strokeStyle = cssVar("--vx-accent", "#d9a441");
      g.globalAlpha = 0.25;
      g.lineWidth = 9;
      g.stroke(path);
      g.globalAlpha = 1;
      g.lineWidth = h.held ? 2.5 : 1.5;
      g.strokeStyle = cssVar("--vx-accent-bright", "#f2c46d");
      g.stroke(path);
      if (h.held) {
        const [x, y] = px({ x: (h.points[4]!.x + h.points[8]!.x) / 2, y: (h.points[4]!.y + h.points[8]!.y) / 2 });
        g.beginPath();
        g.arc(x, y, 14, 0, Math.PI * 2);
        g.stroke();
      }
    }
  }, [frame]);

  const onHands = useCallback((r: Tracked) => {
    const now = performance.now();
    const v = video.current;
    const seen = new Set<string>();
    const views = r.hands.map((h, i) => {
      const a = analyseHand(h, i, true);
      let id = a.observation.id;
      if (seen.has(id)) id = `${id}_2`; // two hands read as the same side
      seen.add(id);
      let sm = smooth.current.get(id);
      if (!sm) smooth.current.set(id, (sm = new LandmarkSmoother(2, 12)));
      const lm = sm.smooth(a.display, r.at);
      const mean = (is: number[], k: "x" | "y") => is.reduce((q, j) => q + at(lm, j)[k], 0) / is.length;
      const palm = [0, 5, 9, 13, 17];
      const wrist = at(h.landmarks, 0), knuckle = at(h.landmarks, 9);
      const ratio = v?.videoWidth ? v.videoWidth / v.videoHeight : 4 / 3;
      const lean = (Math.abs(Math.atan2((knuckle.x - wrist.x) * ratio, wrist.y - knuckle.y)) * 180) / Math.PI;
      const hand: HoloHand = {
        lean, size: Math.hypot((knuckle.x - wrist.x) * ratio, knuckle.y - wrist.y),
        id, gesture: a.classification.gesture, score: a.classification.score,
        palm: { x: mean(palm, "x"), y: mean(palm, "y") }, pinch: { x: mean([4, 8], "x"), y: mean([4, 8], "y") }, tip: { x: at(lm, 8).x, y: at(lm, 8).y },
      };
      return { hand, lm };
    });
    for (const id of [...smooth.current.keys()]) if (!seen.has(id)) smooth.current.delete(id);
    const g = hands.current;
    const commands = g.update(views.map((x) => x.hand), r.at, v?.videoWidth ? v.videoWidth / v.videoHeight : 4 / 3);
    for (const c of commands) run(c, now);
    // straight to the screen: waiting for the next turn of the loop would add a frame
    const d0 = performance.now();
    scene.current?.draw(Math.min(0.05, (now - log.current.shownAt) / 1000), stillWanted.current);
    drawHands(views.map((x) => ({ points: x.lm, held: g.mode === "active" && g.showing.has(x.hand.id) })));
    const L = log.current;
    L.shownAt = performance.now();
    L.times.push(L.shownAt);
    L.hands = views.length;
    L.read = r.ms;
    L.drew = L.shownAt - d0;
    requestAnimationFrame(() => {
      if (!views.length) return;
      L.delays.push(performance.now() - r.at);
      if (L.delays.length > 120) L.delays.shift();
    });
    while (L.times.length && L.shownAt - L.times[0]! > 2000) L.times.shift();
  }, [drawHands, run]);

  // ---- camera and hand tracking
  const start = async () => {
    setAsking(false);
    lent.current ||= !camera.getSnapshot().consent;
    camera.grantConsent();
    camera.attach(video.current);
    if (!(await camera.start({ width: 640, height: 480, fps: scene.current?.software ? 30 : 60 }))) return;
    setTrackerState("starting");
    const tk = new HandTracker();
    tracker.current?.stop();
    tracker.current = tk;
    // without hand tracking the camera has no purpose here
    const failed = () => {
      if (tracker.current !== tk) return;
      setTrackerState("failed");
      camera.stop("tracker_failed");
    };
    try {
      await tk.start();
    } catch {
      failed();
      tk.stop();
      return;
    }
    if (tracker.current !== tk || !video.current || !camera.state.capturing) return tk.stop();
    tk.onHands = (r) => onHandsRef.current(r);
    tk.onFailure = failed;
    tk.follow(video.current);
    setTrackerState("ready");
    for (const c of hands.current.setOn(true)) run(c, performance.now());
  };
  const onHandsRef = useRef(onHands);
  onHandsRef.current = onHands;

  // the camera ended, whatever the reason: no tracking, no control, nothing left on screen
  useEffect(() => {
    if (cam.capturing) return;
    tracker.current?.stop();
    tracker.current = null;
    setTrackerState((s) => (s === "failed" ? s : "off"));
    if (hands.current.mode !== "off") for (const c of hands.current.setOn(false)) run(c, performance.now());
    drawHands([]);
    setLit([]);
  }, [cam.capturing, drawHands, run]);

  useEffect(() => () => {
    camera.stop("closed");
    if (lent.current) camera.revokeConsent();
    lent.current = false;
    camera.attach(null);
    tracker.current?.stop();
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      // the studio behind this view must not undo anything meanwhile
      if ((e.ctrlKey || e.metaKey) && /^[zy]$/i.test(e.key)) {
        e.preventDefault();
        e.stopImmediatePropagation();
      }
      if (e.key !== "Escape") return;
      e.preventDefault();
      e.stopImmediatePropagation();
      close();
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [close]);

  // nothing behind the hologram can be reached with the keyboard while it is open
  useEffect(() => {
    const behind = [...(box.current?.parentElement?.children ?? [])].filter((x) => x !== box.current && !x.hasAttribute("inert"));
    for (const x of behind) x.setAttribute("inert", "");
    return () => { for (const x of behind) x.removeAttribute("inert"); };
  }, []);

  // the meter and the list of gestures are refreshed a few times a second, not with every picture
  useEffect(() => {
    if (!cam.capturing) return;
    const id = setInterval(() => {
      const L = log.current, g = hands.current;
      const held = [...g.showing.values()];
      const pair = held.filter((x) => x === "pinch").length === 2;
      setLit(g.mode === "active" || held.includes("open_palm") ? (pair ? ["pair"] : held) : []);
      const span = L.times.length > 1 ? (L.times[L.times.length - 1]! - L.times[0]!) / 1000 : 0;
      const m = { fps: span ? (L.times.length - 1) / span : 0, p50: quantile(L.delays, 0.5), p95: quantile(L.delays, 0.95), seen: L.hands > 0 };
      setMeter(m);
      const b = box.current;
      if (b) {
        b.dataset.state = JSON.stringify(scene.current?.state());
        b.dataset.fps = m.fps.toFixed(1);
        b.dataset.read = L.read.toFixed(0);
        b.dataset.drew = L.drew.toFixed(0);
        b.dataset.p50 = m.p50.toFixed(0);
        b.dataset.p95 = m.p95.toFixed(0);
      }
    }, 250);
    return () => clearInterval(id);
  }, [cam.capturing]);

  // ---- the mouse does the same things
  const grab = useRef<{ x: number; y: number; moved: number } | null>(null);
  const mouse = {
    onPointerDown: (e: React.PointerEvent) => {
      grab.current = { x: e.clientX, y: e.clientY, moved: 0 };
      e.currentTarget.setPointerCapture(e.pointerId);
    },
    onPointerMove: (e: React.PointerEvent) => {
      const g = grab.current, b = box.current;
      if (!g || !b) return;
      const dx = (e.clientX - g.x) / b.clientWidth, dy = (e.clientY - g.y) / b.clientHeight;
      if (e.shiftKey) scene.current?.carry(dx, dy);
      else scene.current?.turn(dx * 0.7, dy * 0.7);
      grab.current = { x: e.clientX, y: e.clientY, moved: g.moved + Math.abs(e.clientX - g.x) + Math.abs(e.clientY - g.y) };
    },
    onPointerUp: (e: React.PointerEvent) => {
      const g = grab.current, b = box.current;
      grab.current = null;
      if (!g || !b || g.moved > 4) return;
      const q = b.getBoundingClientRect();
      setPart(scene.current?.select((e.clientX - q.left) / q.width, (e.clientY - q.top) / q.height) ?? null);
    },
    onWheel: (e: React.WheelEvent) => scene.current?.scale(e.deltaY > 0 ? 0.92 : 1.08),
  };

  const live = cam.capturing;
  const waiting = cam.phase === "requesting";
  const hint = broken ? tr("broken") : waiting ? tr("waiting") : cam.problem && !live ? t(`sp.problem.${cam.problem}` as MessageKey)
    : trackerState === "failed" ? tr("failed") : !live ? tr("mouse") : trackerState === "starting" ? tr("starting")
    : mode === "active" ? (meter.seen ? tr("active") : tr("lost")) : tr("wake");
  return (
    <div className="vx-holo" ref={box} role="dialog" aria-label={tr("title")} data-testid="holo" data-mode={mode} dir={lang === "ar" ? "rtl" : "ltr"}>
      <video ref={video} muted playsInline aria-hidden className="vx-holo-video" data-live={live} />
      {live && <div className="vx-holo-shade" />}
      <div ref={canvas} className="vx-holo-canvas" {...mouse} />
      <canvas ref={overlay} className="vx-holo-hands" aria-hidden />
      <div className="vx-holo-top">
        <strong>{result.name}</strong>
        {/* while the camera runs, the application's own red badge with its stop button is on top of this view */}
        {!live && <span className="vx-holo-badge" data-testid="holo-camera">{tr("off")}</span>}
        {!live && !asking && !waiting && <button type="button" data-testid="holo-start" onClick={() => setAsking(true)}>{tr("start")}</button>}
        <button type="button" aria-label={tr("close")} data-testid="holo-close" onClick={close}>×</button>
      </div>
      {asking && !live && (
        <div className="vx-holo-ask" data-testid="holo-consent">
          <h3>{tr("consent")}</h3>
          <p>{tr("body")}</p>
          <button type="button" data-testid="holo-allow" onClick={() => void start()}>{tr("allow")}</button>
          <button type="button" className="vx-holo-quiet" data-testid="holo-mouse" onClick={() => setAsking(false)}>{tr("no_camera")}</button>
        </div>
      )}
      {!asking && (
        <ul className="vx-holo-help" data-testid="holo-help">
          {HELP.map(([k, g]) => <li key={k} data-lit={lit.includes(g)}>{tr(k)}</li>)}
        </ul>
      )}
      <div className="vx-holo-foot">
        <span className="vx-holo-hint" data-testid="holo-hint" role="status">{hint}</span>
        {part && <span className="vx-holo-part" data-testid="holo-part"><bdi>{part.replaceAll("_", " ")}</bdi></span>}
        {live && trackerState === "ready" && (
          <small data-testid="holo-meter">
            {tr("tracking")} <bdi>{meter.fps.toFixed(0)} fps</bdi> ({tracker.current?.delegate === "GPU" ? tr("card") : tr("software")}) · {tr("delay")} <bdi>{meter.p50.toFixed(0)} ms</bdi>
          </small>
        )}
      </div>
    </div>
  );
}
