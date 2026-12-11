import { useEffect, useRef, useState } from "react";
import type { SystemStatus } from "../../api/types";
import { useI18n } from "../../i18n/I18n";
import { MoreButton, Panel } from "./Panel";

const BOX = { left: 167, top: 119, width: 335, height: 166 };

function pct(v: number | null | undefined): string {
  return v === null || v === undefined ? "—" : `${Math.round(v)}%`;
}

/**
 * A live value that lights briefly when it changes, not when it first appears (`vx-value-flash`, motion.css):
 * the eye is drawn to what just moved without the wake's reveal flashing every number.
 */
export function LiveValue({ text }: { text: string }) {
  const [changes, setChanges] = useState(0);
  const first = useRef(true);
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    setChanges((n) => n + 1);
  }, [text]);
  return <span key={changes} className={changes ? "vx-value-flash" : undefined}>{text}</span>;
}

/** Twelve hairline ticks between the ring and its outer frame, one every 30°. */
const TICKS = Array.from({ length: 12 }, (_, i) => {
  const a = (i / 12) * 2 * Math.PI;
  const [sx, sy] = [Math.sin(a), -Math.cos(a)];
  const p = (k: number) => `${(48 + sx * k).toFixed(2)} ${(48 + sy * k).toFixed(2)}`;
  return `M${p(43.5)}L${p(46.5)}`;
}).join("");

function Ring({ value }: { value: number | null }) {
  const r = 39;
  const c = 2 * Math.PI * r;
  const v = value === null ? 0 : Math.max(0, Math.min(100, value));
  return (
    <svg className="vx-ring" width="96" height="96" viewBox="0 0 96 96" aria-hidden>
      <circle cx="48" cy="48" r="47.5" className="vx-ring-frame" />
      <path className="vx-ring-ticks" d={TICKS} />
      <circle cx="48" cy="48" r={r} className="vx-ring-track" />
      <circle
        cx="48"
        cy="48"
        r={r}
        className="vx-ring-value"
        strokeDasharray={`${(v / 100) * c} ${c}`}
        transform="rotate(-90 48 48)"
      />
    </svg>
  );
}

export function SystemPanel({ status, onMore }: { status: SystemStatus | null; onMore: () => void }) {
  const { t } = useI18n();
  const m = status?.metrics;
  const rows: { key: "system.cpu" | "system.mem" | "system.gpu"; value: number | null | undefined; title?: string }[] = [
    { key: "system.cpu", value: m?.cpu_percent },
    { key: "system.mem", value: m?.mem_percent },
    { key: "system.gpu", value: m?.gpu_percent, title: t("system.gpu_na") },
  ];
  return (
    <Panel title={t("panel.system")} box={BOX} testId="system-panel" from="start" order={2} action={<MoreButton label={t("system.details")} onClick={onMore} />}>
      <div className="vx-sys">
        <div className="vx-sys-ring" title={t("system.load_hint")} data-motion="icon">
          <Ring value={m?.load_percent ?? null} />
          <div className="vx-sys-ring-label">
            <strong data-testid="core-load"><LiveValue text={pct(m?.load_percent)} /></strong>
            <span>{t("system.core_load")}</span>
          </div>
        </div>
        <div className="vx-sys-bars">
          {rows.map((r) => (
            <div className="vx-sys-row" key={r.key} title={r.title} data-motion="item" data-motion-from="start">
              <span className="vx-sys-label">{t(r.key)}</span>
              <span className="vx-meter">
                <span style={{ width: `${r.value ?? 0}%` }} />
              </span>
              <span className="vx-sys-val" data-testid={`metric-${r.key}`}><LiveValue text={pct(r.value)} /></span>
            </div>
          ))}
        </div>
      </div>
    </Panel>
  );
}
