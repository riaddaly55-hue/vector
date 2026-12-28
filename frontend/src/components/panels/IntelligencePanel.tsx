import { useEffect, useRef, useState } from "react";
import { useI18n } from "../../i18n/I18n";
import { isCovered } from "../../motion/covered";
import { motion } from "../../motion/controller";
import { loopStarted, loopStopped } from "../../motion/frameStats";
import type { MessageKey } from "../../i18n/messages";
import { STILL_TIME } from "../../render/canonical";
import type { CoreState } from "../../orb/states";
import { DEFAULT_ACCENT, mixHex } from "../../theme/accent";
import { MoreButton, Panel } from "./Panel";

const BOX = { left: 1152, top: 119, width: 405, height: 136 };

const AMPLITUDE: Record<CoreState, number> = {
  startup: 0.2, idle: 0.85, listening: 1, thinking: 0.7, processing: 0.7,
  executing: 0.6, responding: 0.9, alert: 0.8, error: 0.1,
  planning: 0.7, verifying: 0.65, awaiting_approval: 0.45, success: 0.95, failure: 0.25,
};

const rgbList = (hex: string) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)).join(",");

/** Strand colours: the accent at the fading edges, its white-hot mix at the centre (the Orb's own ramp). */
export const waveColours = (accent: string) => ({ edge: rgbList(accent), core: rgbList(mixHex(accent, "#ffffff", 0.55)) });

/** Time constant of the amplitude's approach to a new state's level, s. */
const AMP_EASE = 0.33;

/**
 * Live waveform driven by the core state (canvas 2D, ~0.2 ms/frame), drawn in the accent's light. Its pacing
 * comes from the motion controller: it draws at the frame rate of the tier in force, like the Orb, and under
 * reduced motion or the static tier it shows one still frame at the state's level and runs no loop.
 */
function Waveform({ state, accent }: { state: CoreState; accent: string }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const amp = useRef(AMPLITUDE[state]);
  const target = useRef(AMPLITUDE[state]);
  target.current = AMPLITUDE[state];
  const colours = useRef(waveColours(accent));
  colours.current = waveColours(accent);
  const [animated, setAnimated] = useState(() => STILL_TIME === null && motion.frameInterval > 0);
  useEffect(() => {
    if (STILL_TIME !== null) return;
    return motion.subscribe(() => setAnimated(motion.frameInterval > 0));
  }, []);
  // repaints the still frame (no loop) when the state or the accent changes
  const still = useRef<(() => void) | null>(null);

  useEffect(() => {
    const canvas = ref.current;
    const ctx = canvas?.getContext?.("2d");
    if (!canvas || !ctx) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const W = 350;
    const H = 64;
    canvas.width = W * dpr;
    canvas.height = H * dpr;
    ctx.scale(dpr, dpr);
    const paint = (t: number) => {
      ctx.clearRect(0, 0, W, H);
      const mid = H / 2;
      // Envelope measured on the reference: a tall central lobe (±13.5 px), smaller side lobes
      // and long low tails that fade out at the panel edges.
      const env = (x: number) =>
        (0.14 + 0.86 * Math.exp(-Math.pow((x - 0.5) / 0.2, 2))) * Math.pow(Math.sin(Math.PI * x), 0.7);
      const strand = (x: number, l: { f: number; s: number; p: number; a: number }) =>
        mid - Math.sin((x - 0.5) * Math.PI * 2 * l.f + Math.PI / 2 + Math.sin(t * l.s) * 0.9 + l.p) * 19 * l.a * env(x) * amp.current;
      const strands = [
        { f: 2.8, s: 0.9, p: 0, a: 1, w: 2, o: 1 },
        { f: 2.8, s: -0.7, p: 0.35, a: 0.55, w: 1.4, o: 0.7 },
        { f: 2.7, s: 1.1, p: 0.8, a: 0.8, w: 1.2, o: 0.55 },
        { f: 3.0, s: -1.3, p: 1.6, a: -0.45, w: 1, o: 0.45 },
        { f: 2.6, s: 0.6, p: 2.4, a: 0.65, w: 1, o: 0.4 },
        { f: 3.1, s: -0.5, p: 3.2, a: -0.3, w: 0.8, o: 0.3 },
      ];
      const N = 140;
      const { edge, core } = colours.current;
      const fade = (o: number) => {
        const g = ctx.createLinearGradient(0, 0, W, 0);
        g.addColorStop(0, `rgba(${edge},0)`);
        g.addColorStop(0.18, `rgba(${edge},${o * 0.5})`);
        g.addColorStop(0.5, `rgba(${core},${o})`);
        g.addColorStop(0.82, `rgba(${edge},${o * 0.5})`);
        g.addColorStop(1, `rgba(${edge},0)`);
        return g;
      };
      // translucent ribbon between the two main strands
      const a0 = strands[0]!;
      const a1 = strands[1]!;
      ctx.beginPath();
      for (let i = 0; i <= N; i++) ctx.lineTo((i / N) * W, strand(i / N, a0));
      for (let i = N; i >= 0; i--) ctx.lineTo((i / N) * W, strand(i / N, a1));
      ctx.closePath();
      ctx.shadowBlur = 0;
      ctx.fillStyle = fade(0.26);
      ctx.fill();
      ctx.shadowColor = `rgba(${edge},0.7)`;
      for (const l of strands) {
        ctx.beginPath();
        for (let i = 0; i <= N; i++) {
          const x = i / N;
          if (i === 0) ctx.moveTo(0, strand(x, l));
          else ctx.lineTo(x * W, strand(x, l));
        }
        ctx.strokeStyle = fade(l.o);
        ctx.shadowBlur = 8;
        ctx.lineWidth = l.w;
        ctx.stroke();
      }
    };

    if (!animated) {
      // reduced motion, the static tier or a QA still: one frame at the state's level, no loop
      still.current = () => {
        amp.current = target.current;
        paint(STILL_TIME ?? 0);
      };
      still.current();
      return () => {
        still.current = null;
      };
    }

    // The loop is counted by the motion system's leak check (frameStats): it runs only while the panel
    // is mounted, the tier animates and the page is visible, so on the home screen, under reduced motion
    // and in a hidden tab the count drops. It draws at the tier's frame interval, as the Orb does.
    let raf = 0;
    let last = -1;
    let t0 = performance.now();
    let hiddenAt = -1;
    let running = false;
    const draw = (now: number) => {
      raf = requestAnimationFrame(draw);
      const interval = motion.frameInterval;
      if (last >= 0 && now - last < interval * 0.9) return;
      if (isCovered()) return;
      const dt = last < 0 ? 0 : (now - last) / 1000;
      last = now;
      amp.current += (target.current - amp.current) * (1 - Math.exp(-dt / AMP_EASE));
      paint((now - t0) / 1000);
    };
    const start = () => {
      if (!running) {
        running = true;
        loopStarted();
      }
      last = -1;
      raf = requestAnimationFrame(draw);
    };
    const stop = () => {
      cancelAnimationFrame(raf);
      if (running) {
        running = false;
        loopStopped();
      }
    };
    start();
    // the waveform's time pauses while the page is hidden, so it resumes where it was (as the Orb's does)
    const onVis = () => {
      stop();
      if (document.visibilityState === "visible") {
        if (hiddenAt >= 0) t0 += performance.now() - hiddenAt;
        hiddenAt = -1;
        start();
      } else if (hiddenAt < 0) {
        hiddenAt = performance.now();
      }
    };
    document.addEventListener("visibilitychange", onVis);
    return () => {
      stop();
      document.removeEventListener("visibilitychange", onVis);
    };
  }, [animated]);

  useEffect(() => {
    still.current?.();
  }, [state, accent]);

  return <canvas ref={ref} className="vx-wave" aria-hidden />;
}

export const STATE_LABEL: Record<CoreState, MessageKey> = {
  startup: "state.startup", idle: "state.idle", listening: "state.listening", thinking: "state.thinking",
  processing: "state.processing", executing: "state.executing", responding: "state.responding",
  alert: "state.alert", error: "state.error",
  planning: "state.planning", verifying: "state.verifying", awaiting_approval: "state.awaiting_approval",
  success: "state.success", failure: "state.failure",
};

export function IntelligencePanel({ state, onMore, accent = DEFAULT_ACCENT }: { state: CoreState; onMore?: () => void; accent?: string }) {
  const { t } = useI18n();
  const more = onMore ? <MoreButton label={t("scr.models.title")} onClick={onMore} /> : <MoreButton label={t("planned")} disabled />;
  return (
    <Panel title={t("panel.intelligence")} box={BOX} testId="intelligence-panel" tone="lit" from="end" order={2} action={more}>
      <Waveform state={state} accent={accent} />
      <p className="vx-intel-state" data-testid="core-state-label" data-motion="text">
        {/* a new state cross-fades in, in step with the Orb's change of motion */}
        <span key={state} className="vx-text-in">{t(STATE_LABEL[state])}</span>
      </p>
    </Panel>
  );
}
