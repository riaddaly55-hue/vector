/**
 * The spatial intelligence workspace (Phase C Day 5, ADR-0026): camera, on-device object and hand detection,
 * gestures, OCR, structured observations for the Core, and a screen-space Reality Engine model that gestures
 * can turn.
 *
 * Privacy rules this component keeps: the camera starts only from the "Allow and start" button; the header
 * says what the capture tracks are doing (never "off" while one is live); Stop and closing the workspace end
 * every track at once; frames are drawn on this page only and never sent; observations go to the gateway
 * only when the user presses Observe / Read text or answers a Core request; nothing identifies people.
 */
import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import type { PerceptionAsk } from "../chat/store";
import { useI18n } from "../i18n/I18n";
import type { MessageKey } from "../i18n/messages";
import { motion } from "../motion/controller";
import { realityApi } from "../reality/api";
import type { SceneResponse } from "../reality/types";
import { RealityViewer } from "../reality/viewer";
import { createRegistry, dispatch, type ActionId } from "./actions";
import { perceptionApi } from "./api";
import { camera, type CameraProblem } from "./camera";
import type { PerceptionEngine } from "./engine";
import { GestureTracker, LandmarkSmoother, at, type GestureEvent, type GestureMode, type HandFrame } from "./gestures";
import { analyseHand, buildObservation, lumaStats, objectsFrom, type HandAnalysis } from "./observe";
import type { DetectedObject, Explanation, Landmark, TextBlock } from "./types";
import "../reality/reality.css";
import "./perception.css";

export interface PerceptionWorkspaceProps {
  ask: PerceptionAsk | null;
  onAnswered: (id: string) => void;
  onClose: () => void;
  onOpenModeling: (sceneId: string) => void;
}

const BONES: [number, number][] = [
  [0, 1], [1, 2], [2, 3], [3, 4], [0, 5], [5, 6], [6, 7], [7, 8], [5, 9], [9, 10], [10, 11], [11, 12],
  [9, 13], [13, 14], [14, 15], [15, 16], [13, 17], [0, 17], [17, 18], [18, 19], [19, 20],
];
const RESOLUTIONS = [
  { label: "640 × 480", w: 640, h: 480 },
  { label: "1280 × 720", w: 1280, h: 720 },
];
const OBJECT_EVERY_MS = 400;

type EngineState = "idle" | "loading" | "ready" | "missing" | "error";

interface Diag {
  fps: number;
  handMs: number;
  objMs: number;
  brightness: number | null;
  contrast: number | null;
  jitterPx: number | null;
  handArea: number | null;
  handEdge: boolean;
}

function cssVar(name: string, fallback: string): string {
  const v = typeof document === "undefined" ? "" : getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return v || fallback;
}

// camera calibration, plane measurement and AR anchors (docs/spatial.md); uses the camera started here
const SpatialCalibration = lazy(() => import("../spatial/SpatialWorkspace"));

export default function PerceptionWorkspace({ ask, onAnswered, onClose, onOpenModeling }: PerceptionWorkspaceProps) {
  const { t, lang } = useI18n();
  const cam = useSyncExternalStore(camera.subscribe, camera.getSnapshot);
  const video = useRef<HTMLVideoElement>(null);
  const overlay = useRef<HTMLCanvasElement>(null);
  const probe = useRef<HTMLCanvasElement | null>(null);
  const engine = useRef<PerceptionEngine | null>(null);
  const [engineState, setEngineState] = useState<EngineState>("idle");
  const [engineNote, setEngineNote] = useState<string>("");
  const [loadMs, setLoadMs] = useState<number | null>(null);
  // the calibration panel (WP-SPATIAL) shares this workspace's camera; it never starts one itself
  const [calibOpen, setCalibOpen] = useState(false);
  const [objectsOn, setObjectsOn] = useState(true);
  const [handsOn, setHandsOn] = useState(true);
  const [threshold, setThreshold] = useState(0.4);
  const [resolution, setResolution] = useState(0);
  const [objects, setObjects] = useState<DetectedObject[]>([]);
  const [hands, setHands] = useState<HandAnalysis[]>([]);
  const [diag, setDiag] = useState<Diag>({ fps: 0, handMs: 0, objMs: 0, brightness: null, contrast: null, jitterPx: null, handArea: null, handEdge: false });
  const [gestureMode, setGestureMode] = useState<GestureMode>("off");
  const [lastAction, setLastAction] = useState<string | null>(null);
  const [busy, setBusy] = useState<"observe" | "read" | null>(null);
  const [explanation, setExplanation] = useState<Explanation | null>(null);
  const [ocr, setOcr] = useState<{ blocks: TextBlock[]; ms: number } | null>(null);
  const [message, setMessage] = useState<{ text: string; failed: boolean } | null>(null);
  const [xr, setXr] = useState<boolean | null>(null);
  const [scene, setScene] = useState<SceneResponse | null>(null);
  const [answering, setAnswering] = useState<string | null>(null);

  // live results for the loop (React state is refreshed a few times a second for the panels)
  const live = useRef<{ objects: DetectedObject[]; hands: HandAnalysis[]; lastObj: number; frames: number; since: number; handMs: number; objMs: number; prevLm: Landmark[] | null; jitter: number[] }>({
    objects: [], hands: [], lastObj: 0, frames: 0, since: performance.now(), handMs: 0, objMs: 0, prevLm: null, jitter: [],
  });
  const tracker = useRef(new GestureTracker());
  const smoothers = useRef(new Map<string, LandmarkSmoother>());
  const registry = useMemo(() => createRegistry(), []);
  const viewerHost = useRef<HTMLDivElement>(null);
  const viewer = useRef<RealityViewer | null>(null);
  const settings = useRef({ objectsOn, handsOn, threshold });
  settings.current = { objectsOn, handsOn, threshold };

  // ---- lifetime: the camera never outlives the workspace ---------------------------------------------------
  useEffect(() => {
    motion.emit({ type: "workspace.open", id: "perception" });
    camera.attach(video.current);
    const xrApi = (navigator as Navigator & { xr?: { isSessionSupported?: (m: string) => Promise<boolean> } }).xr;
    if (xrApi?.isSessionSupported) void xrApi.isSessionSupported("immersive-ar").then(setXr, () => setXr(false));
    else setXr(false);
    return () => {
      camera.attach(null);
      camera.stop("closed");
      engine.current?.close();
      engine.current = null;
      void import("./ocr").then((m) => m.closeOcr());
      motion.emit({ type: "workspace.close", id: "perception" });
    };
  }, []);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.defaultPrevented) return;
      e.preventDefault();
      onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  // ---- detectors: loaded once the camera is first started -------------------------------------------------
  const loadEngine = useCallback(async () => {
    if (engine.current || engineState === "loading") return;
    setEngineState("loading");
    try {
      const { PerceptionEngine } = await import("./engine");
      const e = await PerceptionEngine.create({ threshold: settings.current.threshold });
      engine.current = e;
      setLoadMs(Math.round(e.load.ms));
      if (!e.hasObjects && !e.hasHands) {
        setEngineState("missing");
        setEngineNote(e.load.errors.join("; "));
      } else {
        setEngineState("ready");
        setEngineNote(e.load.errors.join("; "));
      }
    } catch (err) {
      setEngineState("error");
      setEngineNote(err instanceof Error ? err.message : String(err));
    }
  }, [engineState]);

  const start = useCallback(async () => {
    camera.grantConsent();
    const r = RESOLUTIONS[resolution] ?? RESOLUTIONS[0]!;
    const ok = await camera.start({ deviceId: cam.deviceId, width: r.w, height: r.h });
    if (ok) void loadEngine();
  }, [cam.deviceId, loadEngine, resolution]);

  // ---- gesture actions ------------------------------------------------------------------------------------
  const components = scene?.document.components.map((c) => c.id) ?? [];
  const selected = useRef(-1);
  // the viewer's camera, stamped on its element after a gesture moves it (read by the browser tests)
  const stamp = () => {
    const v = viewer.current?.view(), el = viewerHost.current;
    if (!v || !el) return;
    el.dataset.azimuth = v.azimuth.toFixed(2);
    el.dataset.polar = v.polar.toFixed(2);
    el.dataset.distance = v.distance.toFixed(4);
  };
  const handlers = useMemo(() => ({
    "model.rotate": (dx: number, dy: number) => {
      viewer.current?.orbit(dx * Math.PI * 2.2, dy * Math.PI * 1.4);
      stamp();
    },
    "model.zoom": (dy: number) => {
      viewer.current?.dolly(Math.max(0.7, Math.min(1.4, 1 + dy * 3)));
      stamp();
    },
    "model.play_pause": () => {
      if (viewer.current) viewer.current.playing = !viewer.current.playing;
    },
    "model.reset": () => {
      viewer.current?.reset();
      viewer.current?.frame();
    },
    "model.select_next": () => {
      if (!components.length) return;
      selected.current = (selected.current + 1) % components.length;
      viewer.current?.select(components[selected.current] ?? null);
    },
    "workspace.open_modeling": () => {
      if (scene) onOpenModeling(scene.scene_id);
    },
  }), [components, scene, onOpenModeling]);
  const handlersRef = useRef(handlers);
  handlersRef.current = handlers;

  const onGestureEvents = useCallback((events: GestureEvent[], now: number) => {
    for (const ev of events) {
      if (ev.type === "mode") {
        setGestureMode(ev.mode);
        void perceptionApi.event("gesture_mode_changed", { mode: ev.mode }).catch(() => undefined);
        continue;
      }
      if (tracker.current.mode !== "active") continue;
      const done = dispatch(registry, ev, handlersRef.current, now);
      if (done && ev.type !== "drag") {
        tracker.current.stats.actions++;
        setLastAction(done.action);
        void perceptionApi.event("gesture_action", { action: done.action }).catch(() => undefined);
      } else if (done) setLastAction(done.action);
    }
  }, [registry]);

  const setGestures = (on: boolean) => onGestureEvents(tracker.current.setMode(on ? "armed" : "off"), performance.now());

  // ---- the analysis loop ----------------------------------------------------------------------------------
  useEffect(() => {
    if (cam.phase !== "live" || cam.paused || engineState !== "ready") return;
    let raf = 0;
    let lastVideoTime = -1;
    let panels = 0;
    let probeAt = 0;
    const accent = cssVar("--vx-accent", "#d9a441");
    const bright = cssVar("--vx-accent-bright", "#f2c46d");
    const text = cssVar("--vx-text", "#f4efe6");
    const tick = () => {
      raf = requestAnimationFrame(tick);
      const v = video.current;
      const e = engine.current;
      if (!v || !e || v.readyState < 2 || !v.videoWidth) return;
      if (v.currentTime === lastVideoTime) return;
      lastVideoTime = v.currentTime;
      const now = performance.now();
      const L = live.current;
      const W = v.videoWidth, H = v.videoHeight;
      const s = settings.current;
      if (s.handsOn || tracker.current.mode !== "off") {
        const r = e.detectHands(v, now);
        L.handMs = r.ms;
        L.hands = r.hands.map((h, i) => analyseHand(h, i, true));
        // smoothing for positions used by drags, and a stability figure for diagnostics
        const frame: HandFrame[] = L.hands.map((h) => {
          const id = h.observation.id;
          let sm = smoothers.current.get(id);
          if (!sm) smoothers.current.set(id, (sm = new LandmarkSmoother()));
          const lm = sm.smooth(h.display, now);
          return {
            id,
            gesture: h.classification.gesture,
            score: h.classification.score,
            palm: h.observation.palm_center,
            pinch: { x: (at(lm, 4).x + at(lm, 8).x) / 2, y: (at(lm, 4).y + at(lm, 8).y) / 2 },
          };
        });
        const first = L.hands[0];
        if (first) {
          if (L.prevLm) {
            const d = first.display.reduce((acc, p, i) => acc + Math.hypot(p.x - at(L.prevLm!, i).x, p.y - at(L.prevLm!, i).y), 0) / 21;
            L.jitter.push(d * W);
            if (L.jitter.length > 30) L.jitter.shift();
          }
          L.prevLm = first.display;
        } else L.prevLm = null;
        onGestureEvents(tracker.current.update(frame, now), now);
      } else L.hands = [];
      if (s.objectsOn && now - L.lastObj >= OBJECT_EVERY_MS) {
        const r = e.detectObjects(v, now);
        L.objMs = r.ms;
        L.lastObj = now;
        L.objects = objectsFrom(r.detections.filter((d) => d.score >= s.threshold), W, H, true, "efficientdet_lite0");
      } else if (!s.objectsOn) L.objects = [];
      L.frames++;
      draw(W, H);
      if (now - probeAt > 1000) {
        probeAt = now;
        const c = (probe.current ??= document.createElement("canvas"));
        c.width = 32;
        c.height = 24;
        const ctx = c.getContext("2d", { willReadFrequently: true });
        if (ctx) {
          ctx.drawImage(v, 0, 0, 32, 24);
          const q = lumaStats(ctx.getImageData(0, 0, 32, 24).data);
          setDiag((d) => ({ ...d, brightness: q.brightness, contrast: q.contrast }));
        }
      }
      if (now - panels > 200) {
        panels = now;
        const secs = (now - L.since) / 1000;
        const fps = secs > 0 ? L.frames / secs : 0;
        if (secs > 3) {
          L.frames = 0;
          L.since = now;
        }
        const h0 = L.hands[0];
        const sorted = [...L.jitter].sort((a, b) => a - b);
        setObjects(L.objects);
        setHands(L.hands);
        setDiag((d) => ({
          ...d,
          fps,
          handMs: L.handMs,
          objMs: L.objMs,
          jitterPx: sorted.length > 5 ? (sorted[Math.floor(sorted.length / 2)] ?? null) : null,
          handArea: h0 ? h0.observation.box.w * h0.observation.box.h : null,
          handEdge: !!h0 && (h0.observation.box.x < 0.02 || h0.observation.box.y < 0.02 || h0.observation.box.x + h0.observation.box.w > 0.98 || h0.observation.box.y + h0.observation.box.h > 0.98),
        }));
      }
    };
    const draw = (W: number, H: number) => {
      const c = overlay.current;
      if (!c) return;
      if (c.width !== W || c.height !== H) {
        c.width = W;
        c.height = H;
      }
      const g = c.getContext("2d");
      if (!g) return;
      g.clearRect(0, 0, W, H);
      g.lineWidth = Math.max(2, W / 320);
      g.font = `${Math.round(W / 40)}px system-ui, sans-serif`;
      for (const o of live.current.objects) {
        g.strokeStyle = accent;
        g.strokeRect(o.box.x * W, o.box.y * H, o.box.w * W, o.box.h * H);
        const label = `${o.label} ${Math.round(o.score * 100)}%`;
        const tw = g.measureText(label).width + 8;
        g.fillStyle = "rgba(0,0,0,0.6)";
        g.fillRect(o.box.x * W, Math.max(0, o.box.y * H - W / 32), tw, W / 32);
        g.fillStyle = text;
        g.fillText(label, o.box.x * W + 4, Math.max(W / 40, o.box.y * H - 6));
      }
      for (const h of live.current.hands) {
        g.strokeStyle = bright;
        g.beginPath();
        for (const [a, b] of BONES) {
          g.moveTo(at(h.display, a).x * W, at(h.display, a).y * H);
          g.lineTo(at(h.display, b).x * W, at(h.display, b).y * H);
        }
        g.stroke();
        g.fillStyle = bright;
        for (const p of h.display) {
          g.beginPath();
          g.arc(p.x * W, p.y * H, Math.max(2, W / 260), 0, Math.PI * 2);
          g.fill();
        }
        if (h.classification.gesture) {
          const w0 = at(h.display, 0);
          g.fillStyle = text;
          g.fillText(`${h.classification.gesture} ${Math.round(h.classification.score * 100)}%`, w0.x * W, Math.min(H - 4, w0.y * H + W / 30));
        }
      }
    };
    raf = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(raf);
      overlay.current?.getContext("2d")?.clearRect(0, 0, overlay.current.width, overlay.current.height);
    };
  }, [cam.phase, cam.paused, engineState, onGestureEvents]);

  // the camera stopped: nothing stays on screen and gestures switch off
  useEffect(() => {
    if (cam.capturing) return;
    live.current.objects = [];
    live.current.hands = [];
    setObjects([]);
    setHands([]);
    if (tracker.current.mode !== "off") onGestureEvents(tracker.current.setMode("off"), performance.now());
  }, [cam.capturing, onGestureEvents]);

  // ---- observations ---------------------------------------------------------------------------------------
  const snapshot = (): HTMLCanvasElement | null => {
    const v = video.current;
    if (!v || !v.videoWidth) return null;
    const c = document.createElement("canvas");
    c.width = v.videoWidth;
    c.height = v.videoHeight;
    c.getContext("2d")?.drawImage(v, 0, 0);
    return c; // stays in this page; used for OCR only
  };

  const observe = useCallback(async (opts: { read: boolean; requestId: string | null; conversationId: string | null }) => {
    const v = video.current;
    const e = engine.current;
    if (!v || !e || !camera.state.capturing) return false;
    setBusy(opts.read ? "read" : "observe");
    setMessage(null);
    try {
      const now = performance.now();
      const W = v.videoWidth, H = v.videoHeight;
      const timings: Record<string, number> = {};
      const od = e.detectObjects(v, now);
      timings.objects = od.ms;
      const hd = e.detectHands(v, now + 1);
      timings.hands = hd.ms;
      let text: TextBlock[] = [];
      if (opts.read) {
        const c = snapshot();
        if (c) {
          const { recognise } = await import("./ocr");
          const r = await recognise(c);
          text = r.blocks;
          timings.ocr = r.ms;
          setOcr({ blocks: r.blocks, ms: r.ms });
          void perceptionApi.event("ocr_run", { blocks: r.blocks.length, ms: Math.round(r.ms) }).catch(() => undefined);
          c.width = c.height = 0;
        }
      }
      const models = [...e.models];
      if (opts.read) models.push({ task: "ocr", name: "tesseract_eng_ara_best_int", version: "tesseract.js-7.0.0", licence: "Apache-2.0", delegate: "wasm" });
      const obs = buildObservation({
        requestId: opts.requestId,
        width: W,
        height: H,
        mirrored: true,
        objects: objectsFrom(od.detections.filter((d) => d.score >= settings.current.threshold), W, H, true, "efficientdet_lite0"),
        hands: hd.hands.map((h, i) => analyseHand(h, i, true).observation),
        text,
        models,
        threshold: settings.current.threshold,
        timings,
        quality: { brightness: diag.brightness, contrast: diag.contrast, frames: Math.max(1, live.current.frames) },
      });
      const res = await perceptionApi.observe(obs, opts.conversationId);
      const lx = lang === "ar" ? (await perceptionApi.latest("ar", opts.conversationId)).explanation : res.explanation;
      setExplanation(lx);
      return true;
    } catch (err) {
      setMessage({ text: err instanceof Error ? err.message : String(err), failed: true });
      return false;
    } finally {
      setBusy(null);
    }
  }, [diag.brightness, diag.contrast, lang]);

  // a Core request: answered with the current view when the camera is on; otherwise the user decides
  useEffect(() => {
    if (!ask || answering === ask.id) return;
    if (!cam.capturing || cam.paused || engineState !== "ready") return;
    setAnswering(ask.id);
    void observe({ read: ask.kind === "read_text", requestId: ask.id, conversationId: ask.conversationId }).finally(() => onAnswered(ask.id));
  }, [ask, answering, cam.capturing, cam.paused, engineState, observe, onAnswered]);

  const decline = () => {
    if (!ask) return;
    void perceptionApi.decline(ask.id).catch(() => undefined);
    onAnswered(ask.id);
  };

  // ---- the screen-space model --------------------------------------------------------------------------
  useEffect(() => {
    void realityApi.list().then(async (r) => {
      const first = r.items[0];
      if (!first) return;
      const s = await realityApi.scene(first.scene_id);
      setScene(s);
    }).catch(() => undefined);
  }, []);
  useEffect(() => {
    if (!scene || !viewerHost.current || !RealityViewer.supported()) return;
    const v = new RealityViewer(viewerHost.current, { accent: cssVar("--vx-accent", "") || undefined });
    viewer.current = v;
    let alive = true;
    void realityApi.geometry(scene.scene_id).then((g) => {
      if (!alive) return;
      v.setScene(scene.document, g.components, scene.state.build.kinematics.laws);
      v.frame();
      stamp();
    }).catch(() => undefined);
    return () => {
      alive = false;
      v.dispose();
      viewer.current = null;
    };
  }, [scene]);

  // ---- view ------------------------------------------------------------------------------------------------
  const camLabel: MessageKey = cam.capturing ? (cam.paused ? "sp.cam.paused" : "sp.cam.on") : cam.phase === "requesting" ? "sp.cam.requesting" : cam.phase === "error" ? "sp.cam.error" : "sp.cam.off";
  const problemKey = (p: CameraProblem) => `sp.problem.${p}` as MessageKey;
  const advice: MessageKey[] = [];
  if (diag.brightness !== null && diag.brightness < 0.18) advice.push("sp.d.too_dark");
  if (diag.brightness !== null && diag.brightness > 0.85) advice.push("sp.d.too_bright");
  if (diag.contrast !== null && diag.contrast < 0.12) advice.push("sp.d.low_contrast");
  if (diag.handArea !== null && diag.handArea < 0.015) advice.push("sp.d.hand_far");
  if (diag.handEdge) advice.push("sp.d.hand_edge");
  const showConsent = !cam.consent && !cam.capturing;
  const askKey: MessageKey | null = ask ? (ask.kind === "read_text" ? "sp.ask.read_text" : "sp.ask.observe") : null;

  return (
    <section className="vx-model vx-sp" role="dialog" aria-modal="true" aria-label={t("sp.title")} data-testid="perception-workspace" dir={lang === "ar" ? "rtl" : "ltr"}>
      <header className="vx-model-head">
        <span className="vx-model-emblem" aria-hidden />
        <h2>{t("sp.title")}</h2>
        <span className="vx-sp-cam" data-testid="camera-indicator" data-capturing={cam.capturing} data-phase={cam.phase} role="status" aria-live="polite">
          <span className="vx-sp-dot" aria-hidden />
          {t(camLabel)}
          {cam.capturing && cam.settings && <bdi className="vx-sp-res">{cam.settings.width}×{cam.settings.height}</bdi>}
        </span>
        {cam.capturing && (
          <button type="button" className="vx-sp-stop" data-testid="camera-stop" onClick={() => camera.stop("user")}>{t("sp.cam.stop")}</button>
        )}
        <button type="button" className="vx-sp-calib" data-testid="calibration-toggle" aria-pressed={calibOpen} onClick={() => setCalibOpen((v) => !v)}>
          {t("sc.open")}
        </button>
        <span className="vx-model-note-head">{t("sp.local")}</span>
        <button type="button" className="vx-model-x" aria-label={t("sp.close")} title={t("sp.close")} onClick={onClose}>×</button>
      </header>

      {calibOpen && (
        <Suspense fallback={<p className="vx-sr" role="status">{t("sc.title")}</p>}>
          <div className="vx-sp-calib-panel">
            <SpatialCalibration onClose={() => setCalibOpen(false)} />
          </div>
        </Suspense>
      )}
      <div className="vx-sp-main" hidden={calibOpen}>
        {askKey && (
          <div className="vx-sp-ask" role="alert" data-testid="perception-ask">
            <span>{t(askKey)}</span>
            {cam.capturing && engineState === "ready" ? <span className="vx-model-dim">{t("sp.ask.answering")}</span> : (
              <>
                {!showConsent && <button type="button" onClick={() => void start()}>{t("sp.cam.start")}</button>}
                <button type="button" data-testid="perception-decline" onClick={decline}>{t("sp.ask.decline")}</button>
              </>
            )}
          </div>
        )}
        <div className="vx-sp-stage" dir="ltr">
          <video ref={video} className="vx-sp-video" playsInline muted aria-hidden data-capturing={cam.capturing} />
          <canvas ref={overlay} className="vx-sp-overlay" aria-hidden />
          {showConsent && (
            <div className="vx-sp-consent" data-testid="camera-consent" dir={lang === "ar" ? "rtl" : "ltr"}>
              <h3>{t("sp.consent.title")}</h3>
              <p>{t("sp.consent.body")}</p>
              <div className="vx-sp-row">
                <button type="button" data-testid="camera-allow" onClick={() => void start()}>{t("sp.consent.allow")}</button>
                <button type="button" className="vx-sp-quiet" onClick={ask ? decline : onClose}>{t("sp.consent.not_now")}</button>
              </div>
            </div>
          )}
          {!showConsent && !cam.capturing && (
            <div className="vx-sp-idle" dir={lang === "ar" ? "rtl" : "ltr"}>
              {cam.problem && <p className="vx-model-msg" data-failed="true" data-testid="camera-problem">{t(problemKey(cam.problem))}</p>}
              <button type="button" data-testid="camera-start" onClick={() => void start()}>{t("sp.cam.start")}</button>
            </div>
          )}
          {cam.capturing && engineState === "loading" && <p className="vx-model-overlay">{t("sp.models.loading")}</p>}
          {engineState === "missing" && <p className="vx-model-overlay" data-failed="true">{t("sp.models.missing")}</p>}
        </div>
        <div className="vx-sp-bar">
          {cam.capturing && (cam.paused
            ? <button type="button" onClick={() => camera.resume()}>{t("sp.cam.resume")}</button>
            : <button type="button" onClick={() => camera.pause()}>{t("sp.cam.pause")}</button>)}
          <label>
            {t("sp.cam.device")}
            <select value={cam.deviceId ?? ""} disabled={!cam.capturing} onChange={(e) => {
              const r = RESOLUTIONS[resolution] ?? RESOLUTIONS[0]!;
              void camera.start({ deviceId: e.target.value || null, width: r.w, height: r.h });
            }}>
              {cam.devices.length === 0 && <option value="">—</option>}
              {cam.devices.map((d) => <option key={d.id} value={d.id}>{d.label}</option>)}
            </select>
          </label>
          <label>
            {t("sp.cam.resolution")}
            <select value={resolution} onChange={(e) => {
              const i = Number(e.target.value);
              setResolution(i);
              const r = RESOLUTIONS[i] ?? RESOLUTIONS[0]!;
              if (cam.capturing) void camera.start({ deviceId: cam.deviceId, width: r.w, height: r.h });
            }}>
              {RESOLUTIONS.map((r, i) => <option key={r.label} value={i}>{r.label}</option>)}
            </select>
          </label>
          <label className="vx-model-check"><input type="checkbox" checked={objectsOn} onChange={(e) => setObjectsOn(e.target.checked)} />{t("sp.objects")}</label>
          <label className="vx-model-check"><input type="checkbox" checked={handsOn} onChange={(e) => setHandsOn(e.target.checked)} />{t("sp.hands")}</label>
          <label>
            {t("sp.threshold")}
            <input type="range" min={0.2} max={0.8} step={0.05} value={threshold} onChange={(e) => setThreshold(Number(e.target.value))} />
            <output>{threshold.toFixed(2)}</output>
          </label>
        </div>
      </div>

      <aside className="vx-model-right vx-sp-side">
        <div className="vx-model-box">
          <h3>{t("sp.observation")}</h3>
          <div className="vx-sp-row">
            <button type="button" data-testid="observe" disabled={!cam.capturing || engineState !== "ready" || busy !== null} onClick={() => void observe({ read: false, requestId: null, conversationId: null })}>
              {busy === "observe" ? t("sp.observing") : t("sp.observe")}
            </button>
            <button type="button" data-testid="read-text" disabled={!cam.capturing || engineState !== "ready" || busy !== null} onClick={() => void observe({ read: true, requestId: null, conversationId: null })}>
              {busy === "read" ? t("sp.reading") : t("sp.read")}
            </button>
          </div>
          <p className="vx-model-dim">{t("sp.classes")}</p>
          {message && <p className="vx-model-msg" data-failed={message.failed}>{message.text}</p>}
          {explanation && (
            <div className="vx-sp-explain" data-testid="observation-explanation">
              <p>{explanation.summary}</p>
              {explanation.observed.length > 0 && <><h4>{t("sp.observed")}</h4><ul>{explanation.observed.map((o) => <li key={o}>{o}</li>)}</ul></>}
              {explanation.inferred.length > 0 && <><h4>{t("sp.inferred")}</h4><ul>{explanation.inferred.map((o) => <li key={o}>{o}</li>)}</ul></>}
              <h4>{t("sp.not_established")}</h4>
              <ul className="vx-model-dim">{explanation.not_established.map((o) => <li key={o}>{o}</li>)}</ul>
              <div className="vx-sp-row">
                <button type="button" data-testid="remember" onClick={() => void perceptionApi.remember(lang).then(() => setMessage({ text: t("sp.remembered"), failed: false }), (e: unknown) => setMessage({ text: String(e instanceof Error ? e.message : e), failed: true }))}>{t("sp.remember")}</button>
                <button type="button" className="vx-sp-quiet" onClick={() => void perceptionApi.forget().then(() => { setExplanation(null); setOcr(null); setMessage({ text: t("sp.forgotten"), failed: false }); }, () => undefined)}>{t("sp.forget")}</button>
              </div>
            </div>
          )}
          {ocr && (
            <div className="vx-sp-ocr" data-testid="ocr-result">
              <h4>{t("sp.text")}</h4>
              {ocr.blocks.length === 0 ? <p className="vx-model-dim">{t("sp.no_text")}</p> : (
                <ul>{ocr.blocks.map((b, i) => <li key={i} dir="auto"><bdi>{b.text}</bdi> <span className="vx-model-dim">{Math.round(b.confidence * 100)}%</span></li>)}</ul>
              )}
            </div>
          )}
          {!explanation && objects.length > 0 && (
            <ul className="vx-sp-live">{objects.slice(0, 8).map((o) => <li key={o.id}>{o.label} <span className="vx-model-dim">{Math.round(o.score * 100)}%</span></li>)}</ul>
          )}
        </div>

        <div className="vx-model-box" data-testid="gesture-panel" data-mode={gestureMode}>
          <h3>{t("sp.gestures")}</h3>
          <div className="vx-sp-row">
            <button type="button" data-testid="gesture-toggle" disabled={!cam.capturing} onClick={() => setGestures(gestureMode === "off")}>
              {gestureMode === "off" ? t("sp.g.enable") : t("sp.g.disable")}
            </button>
            <span className="vx-sp-mode" data-testid="gesture-mode">{t(`sp.g.mode.${gestureMode}` as MessageKey)}</span>
          </div>
          <dl className="vx-model-kv">
            {hands.length === 0 && <><dt>{t("sp.hands")}</dt><dd>{t("sp.g.none")}</dd></>}
            {hands.map((h) => (
              <HandRow key={h.observation.id} h={h} t={t} />
            ))}
            <dt>{t("sp.g.last")}</dt><dd data-testid="gesture-last">{lastAction ?? "—"}</dd>
          </dl>
          <details>
            <summary>{t("sp.g.bindings")}</summary>
            <ul className="vx-model-dim">{registry.bindings.map((b) => <li key={b.on}>{t(`sp.a.${b.action}` as MessageKey)}</li>)}</ul>
          </details>
        </div>

        <div className="vx-model-box vx-sp-model">
          <h3>{t("sp.model")}</h3>
          <p className="vx-model-dim">{t("sp.model.note")}</p>
          {scene ? <div className="vx-sp-viewer" ref={viewerHost} data-testid="sp-viewer" /> : <p className="vx-model-dim">{t("sp.model.none")}</p>}
        </div>

        <details className="vx-model-box vx-sp-diag" data-testid="diagnostics">
          <summary><h3>{t("sp.diag")}</h3></summary>
          <dl className="vx-model-kv">
            <dt>{t("sp.d.fps")}</dt><dd>{diag.fps.toFixed(1)} fps</dd>
            <dt>{t("sp.d.hand_ms")}</dt><dd>{diag.handMs.toFixed(0)} ms</dd>
            <dt>{t("sp.d.obj_ms")}</dt><dd>{diag.objMs.toFixed(0)} ms</dd>
            <dt>{t("sp.d.load")}</dt><dd>{loadMs === null ? "—" : `${loadMs} ms`}</dd>
            <dt>{t("sp.d.delegate")}</dt><dd>WASM · CPU</dd>
            <dt>{t("sp.d.brightness")}</dt><dd>{diag.brightness === null ? "—" : diag.brightness.toFixed(2)}</dd>
            <dt>{t("sp.d.contrast")}</dt><dd>{diag.contrast === null ? "—" : diag.contrast.toFixed(2)}</dd>
            <dt>{t("sp.d.jitter")}</dt><dd>{diag.jitterPx === null ? "—" : `${diag.jitterPx.toFixed(1)} px/frame`}</dd>
            <dt>{t("sp.d.xr")}</dt><dd>{xr === null ? "—" : xr ? t("sp.d.xr_yes") : t("sp.d.xr_no")}</dd>
          </dl>
          <p className="vx-model-dim">{advice.length ? advice.map((a) => t(a)).join(" ") : t("sp.d.ok")}</p>
          <p className="vx-model-dim">{t("sp.d.levels")}: {t("sp.d.levels_note")}</p>
          {engineNote && <p className="vx-model-dim">{engineNote}</p>}
          {cam.consent && <button type="button" className="vx-sp-quiet" onClick={() => camera.revokeConsent()}>{t("sp.consent.revoke")}</button>}
        </details>
      </aside>
    </section>
  );
}

function HandRow({ h, t }: { h: HandAnalysis; t: (k: MessageKey) => string }) {
  const g = h.classification.gesture;
  return (
    <>
      <dt>{h.observation.handedness}</dt>
      <dd data-testid={`hand-${h.observation.id}`}>
        {g ? `${t(`sp.g.${g}` as MessageKey)} ${Math.round(h.classification.score * 100)}%` : "—"}
        {h.observation.orientation && <span className="vx-model-dim"> · {h.observation.orientation.roll_deg}°</span>}
      </dd>
    </>
  );
}

export type { ActionId };
