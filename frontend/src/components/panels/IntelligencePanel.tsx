import { useEffect, useRef } from "react";
import { useI18n } from "../../i18n/I18n";
import type { MessageKey } from "../../i18n/messages";
import type { CoreState } from "../core/EnergyCore";
import { MoreButton, Panel } from "./Panel";

const BOX = { left: 1152, top: 119, width: 405, height: 136 };

const AMPLITUDE: Record<CoreState, number> = {
  startup: 0.2, idle: 0.75, listening: 1, thinking: 0.7, processing: 0.7,
  executing: 0.6, responding: 0.9, alert: 0.8, error: 0.1,
};

/** Live waveform driven by the Energy Core state (canvas 2D, ~0.2 ms/frame). */
function Waveform({ state }: { state: CoreState }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const amp = useRef(AMPLITUDE[state]);
  const target = useRef(AMPLITUDE[state]);
  target.current = AMPLITUDE[state];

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
    const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
    let raf = 0;
    let t0 = performance.now();
    const draw = (now: number) => {
      const t = ((now - t0) / 1000) * (reduce ? 0.1 : 1);
      amp.current += (target.current - amp.current) * 0.05;
      ctx.clearRect(0, 0, W, H);
      const mid = H / 2;
      const env = (x: number) => Math.exp(-Math.pow((x - 0.5) / 0.26, 2));
      const lines = [
        { f: 3.1, s: 1.3, p: 0, a: 1, w: 2.2, o: 0.9 },
        { f: 2.3, s: -0.9, p: 1.2, a: 0.8, w: 1.6, o: 0.6 },
        { f: 4.2, s: 1.7, p: 2.4, a: 0.6, w: 1.2, o: 0.45 },
        { f: 1.7, s: -1.4, p: 3.3, a: 0.9, w: 1.2, o: 0.4 },
        { f: 2.8, s: 0.7, p: 4.1, a: 0.7, w: 1, o: 0.3 },
      ];
      for (const l of lines) {
        ctx.beginPath();
        for (let i = 0; i <= 120; i++) {
          const x = i / 120;
          const y = mid + Math.sin(x * Math.PI * 2 * l.f + t * l.s * 2 + l.p) * 20 * l.a * env(x) * amp.current;
          if (i === 0) ctx.moveTo(x * W, y);
          else ctx.lineTo(x * W, y);
        }
        const g = ctx.createLinearGradient(0, 0, W, 0);
        g.addColorStop(0, "rgba(110,225,240,0)");
        g.addColorStop(0.5, `rgba(140,235,248,${l.o})`);
        g.addColorStop(1, "rgba(110,225,240,0)");
        ctx.strokeStyle = g;
        ctx.shadowColor = "rgba(120,230,245,0.6)";
        ctx.shadowBlur = 6;
        ctx.lineWidth = l.w;
        ctx.stroke();
      }
      raf = requestAnimationFrame(draw);
    };
    raf = requestAnimationFrame(draw);
    const onVis = () => {
      cancelAnimationFrame(raf);
      if (document.visibilityState === "visible") {
        t0 = performance.now() - 1;
        raf = requestAnimationFrame(draw);
      }
    };
    document.addEventListener("visibilitychange", onVis);
    return () => {
      cancelAnimationFrame(raf);
      document.removeEventListener("visibilitychange", onVis);
    };
  }, []);

  return <canvas ref={ref} className="vx-wave" aria-hidden />;
}

export const STATE_LABEL: Record<CoreState, MessageKey> = {
  startup: "state.startup", idle: "state.idle", listening: "state.listening", thinking: "state.thinking",
  processing: "state.thinking", executing: "state.executing", responding: "state.responding",
  alert: "state.alert", error: "state.error",
};

export function IntelligencePanel({ state }: { state: CoreState }) {
  const { t } = useI18n();
  return (
    <Panel title={t("panel.intelligence")} box={BOX} testId="intelligence-panel" className="vx-panel-lit" action={<MoreButton label={t("planned")} disabled />}>
      <Waveform state={state} />
      <p className="vx-intel-state" data-testid="core-state-label">{t(STATE_LABEL[state])}</p>
    </Panel>
  );
}
