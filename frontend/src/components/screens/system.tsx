/*
 * System screens of the design sheet: settings, platforms, proactive, performance and the 3D
 * explanation window. Window px measured on the sheet; content is live data or a real setting.
 */
import { useState } from "react";
import { api } from "../../api/client";
import { useI18n } from "../../i18n/I18n";
import type { MessageKey } from "../../i18n/messages";
import { ORB_ART } from "../../orb/art";
import { ACCENT_SWATCHES, CORE_TIERS, THEMES, type CoreTierSetting } from "../../theme/accent";
import { IconBox, IconCube, IconEye, IconLayers } from "../icons";
import { CalendarCheck, CloudSync, DeviceFamily, HoloStand, orbArtBox } from "./illustrations";
import { at, mid, ScreenWindow, type HeaderSpec, type NavSpec } from "./ScreenWindow";
import {
  IconAndroid, IconApple, IconAtom, IconCalendar, IconDrop, IconEyeCircle, IconFlask, IconFrame, IconGlobe,
  IconHand, IconHeart, IconPenguin, IconPeople, IconPlanet, IconPlay, IconPuzzle, IconPulse, IconShield,
  IconSigma, IconSliders, IconSpark, IconTarget, IconWindows, IconBolt, IconChecklist,
} from "./screenIcons";
import { capById, type ScreenProps } from "./types";

/* ------------------------------------------------------------------ settings */

/**
 * Theme card: a miniature V.E.C.T.O.R. panel lit in the theme's accent (chamfered glass, the accent line,
 * a status dot, two text lines and a meter), so the choice previews the interface it changes.
 */
function ThemePreview({ hex }: { hex: string }) {
  return (
    <svg width="35" height="26" viewBox="0 0 35 26" aria-hidden className="vx-ill">
      <path d="M4.5 0.5H34.5V21.5L30.5 25.5H0.5V4.5Z" className="vx-theme-panel" />
      <path d="M0.5 10V4.5L4.5 0.5H21" fill="none" stroke={hex} strokeWidth="1" />
      <circle cx="7.5" cy="11.5" r="2" fill={hex} />
      <path d="M12.5 10H28.5M12.5 13.5H23" stroke="var(--vx-grey-300)" strokeOpacity="0.65" strokeWidth="1.1" strokeLinecap="round" />
      <rect x="5" y="18.5" width="24" height="2" rx="1" className="vx-theme-track" />
      <rect x="5" y="18.5" width="15" height="2" rx="1" fill={hex} />
    </svg>
  );
}

/** Lit quality bars (of four) of each Core Style glyph; "auto" (chosen from the hardware) draws a circular arrow. */
const TIER_LEVEL: Record<CoreTierSetting, number> = { auto: 0, ultra: 4, balanced: 3, low: 2, static: 1 };

/**
 * Core Style glyph: the rendering quality as bars inside a ring. It is deliberately not a picture of an orb:
 * the Orb only ever appears as the official art (docs/orb-identity-and-motion-spec.md, I-2).
 */
function TierGlyph({ tier }: { tier: CoreTierSetting }) {
  const level = TIER_LEVEL[tier];
  return (
    <svg width="29" height="29" viewBox="0 0 29 29" aria-hidden className="vx-ill">
      <circle cx="14.5" cy="14.5" r="13.2" className="vx-tier-ring" />
      {tier === "auto" ? (
        <path className="vx-tier-auto" d="M20 14.5a5.5 5.5 0 1 1-1.61-3.89M17.94 8.05L18.39 10.61L15.83 10.16" />
      ) : (
        [0, 1, 2, 3].map((i) => {
          const h = 3 + i * 2.6;
          return <rect key={i} x={8.6 + i * 3.4} y={19.6 - h} width="2.2" height={h} rx="0.6" className="vx-tier-bar" data-on={i < level} />;
        })
      )}
    </svg>
  );
}

/** The Settings preview of the Core: the official Orb art, unaltered, at r95 28 px in its 71.4 px box. */
const PREVIEW = 71.4;
const PREVIEW_ART = orbArtBox(PREVIEW / 2, PREVIEW / 2, 28);

export function SettingsScreen({ data, actions }: ScreenProps) {
  const { t, lang, setLang } = useI18n();
  const [tab, setTab] = useState<"general" | "appearance">("appearance");
  const header: HeaderSpec = { y: 11.3, brand: 45, sep: 132, title: 143, search: 399, close: 422, logo: { x: 28, r: 7.5, kind: "disc" }, brandSize: 11.7 };
  const nav: NavSpec = {
    box: [12, 27, 105, 132], ys: [37, 58.5, 80, 101, 124.5, 147.5], h: 19, icon: 27, label: 44, separate: true,
    items: [
      { key: "scr.settings.general", Icon: IconSliders, active: tab === "general", onSelect: () => setTab("general") },
      { key: "scr.settings.appearance", Icon: IconDrop, active: tab === "appearance", onSelect: () => setTab("appearance") },
      { key: "scr.settings.models", Icon: IconPeople, onSelect: () => actions.open("models") },
      { key: "scr.settings.agents", Icon: IconTarget, onSelect: () => actions.open("agents") },
      { key: "scr.settings.privacy", Icon: IconShield, onSelect: actions.openGuardian },
      { key: "scr.settings.integrations", Icon: IconPuzzle, onSelect: () => actions.open("platforms") },
    ],
  };
  const accent = actions.accent;
  const themeOf = THEMES.find((th) => th.hex === accent)?.id;
  const s = data.status;
  return (
    <ScreenWindow id="settings" title="scr.settings.title" header={header} nav={nav} onClose={actions.close}>
      <div className="vx-win-box vx-settings" style={at(127, 27, 303, 139)}>
        {tab === "appearance" ? (
          <>
            <span className="vx-set-label" style={mid(11, 9.7, 100, 12)}>{t("scr.settings.theme")}</span>
            <div role="radiogroup" aria-label={t("scr.settings.theme")}>
              {THEMES.map((th, i) => (
                <button
                  key={th.id}
                  type="button"
                  role="radio"
                  aria-checked={themeOf === th.id}
                  className="vx-theme-card"
                  style={at(29 + i * 55.7, 19, 43, 36)}
                  onClick={() => actions.setAccent(th.hex)}
                  aria-label={t(`scr.settings.theme.${th.id}` as MessageKey)}
                  title={t(`scr.settings.theme.${th.id}` as MessageKey)}
                >
                  <ThemePreview hex={th.hex} />
                </button>
              ))}
            </div>
            <span className="vx-set-label" style={mid(11, 64.7, 100, 12)}>{t("scr.settings.accent")}</span>
            <div role="radiogroup" aria-label={t("scr.settings.accent")}>
              {ACCENT_SWATCHES.map((hex, i) => (
                <button
                  key={hex}
                  type="button"
                  role="radio"
                  aria-checked={accent === hex}
                  className="vx-swatch"
                  style={{ ...mid(30.3 + i * 27.3, 80.7, 13.4, 13.4), background: hex, color: hex }}
                  onClick={() => actions.setAccent(hex)}
                  aria-label={`${t("scr.settings.accent")} ${hex}`}
                  title={hex}
                />
              ))}
            </div>
            <span className="vx-set-label" style={mid(11, 100, 100, 12)}>{t("scr.settings.core")}</span>
            <div role="radiogroup" aria-label={t("scr.settings.core")}>
              {CORE_TIERS.map((tier, i) => (
                <button
                  key={tier}
                  type="button"
                  role="radio"
                  aria-checked={actions.coreTier === tier}
                  className="vx-core-style"
                  style={mid(29.5 + i * 39.2, 118, 29, 29)}
                  onClick={() => actions.setCoreTier(tier)}
                  aria-label={t(`scr.settings.tier.${tier}` as MessageKey)}
                  title={t(`scr.settings.tier.${tier}` as MessageKey)}
                >
                  <TierGlyph tier={tier} />
                </button>
              ))}
            </div>
          </>
        ) : (
          <>
            <span className="vx-set-label" style={mid(11, 9.7, 200, 12)}>{t("scr.settings.language")}</span>
            <div role="radiogroup" aria-label={t("scr.settings.language")}>
              {(["en", "ar"] as const).map((l, i) => (
                <button key={l} type="button" role="radio" aria-checked={lang === l} className="vx-lang" style={at(11 + i * 74, 19, 68, 20)} onClick={() => setLang(l)} lang={l}>
                  {l === "en" ? "English" : "العربية"}
                </button>
              ))}
            </div>
            {s && (
              <dl className="vx-set-facts" style={at(11, 52, 280, 70)}>
                <div><dt>{t("system.profile")}</dt><dd>{s.profile} · v{s.version}</dd></div>
                <div><dt>{t("system.environment")}</dt><dd>{s.environment}</dd></div>
                <div><dt>{t("system.tier")}</dt><dd>{s.hardware.recommended_hud_tier}</dd></div>
              </dl>
            )}
          </>
        )}
      </div>
      <span className="vx-win-ill vx-big-orb" style={mid(395 - PREVIEW / 2, 100.7, PREVIEW, PREVIEW)} aria-hidden>
        <img src={ORB_ART.url} alt="" draggable={false} style={{ left: PREVIEW_ART.x, top: PREVIEW_ART.y, width: PREVIEW_ART.width, height: PREVIEW_ART.height }} />
        <svg className="vx-big-orb-brackets" width={PREVIEW} height={PREVIEW} viewBox={`0 0 ${PREVIEW} ${PREVIEW}`}>
          <path d="M0.5 9V0.5H9M62.4 0.5H70.9V9M70.9 62.4V70.9H62.4M9 70.9H0.5V62.4" />
        </svg>
      </span>
    </ScreenWindow>
  );
}

/* ------------------------------------------------------------------ platforms */

const PLATFORMS: { key: MessageKey; Icon: typeof IconWindows; os?: string; web?: boolean }[] = [
  { key: "scr.platforms.windows", Icon: IconWindows, os: "windows" },
  { key: "scr.platforms.macos", Icon: IconApple, os: "darwin" },
  { key: "scr.platforms.linux", Icon: IconPenguin, os: "linux" },
  { key: "scr.platforms.android", Icon: IconAndroid },
  { key: "scr.platforms.web", Icon: IconGlobe, web: true },
];

export function PlatformsScreen({ data, actions }: ScreenProps) {
  const { t } = useI18n();
  const header: HeaderSpec = { y: 20, brand: 88, sep: 179, title: 186, logo: { x: 70, r: 9, kind: "ring" }, brandSize: 12.7, titleSize: 8.9 };
  const host = data.status?.hardware.os.toLowerCase();
  const cross = capById(data.caps, "platform.cross");
  const ys = [15, 39, 62.3, 84.3, 107.7];
  return (
    <ScreenWindow
      id="platforms"
      title="scr.platforms.title"
      header={header}
      onClose={actions.close}
      head={
        <svg className="vx-win-slant" width="526" height="40" viewBox="0 0 526 40" aria-hidden>
          <path d="M14 38L14 30L34 30L52 8L408 8L398 31L522 31" />
        </svg>
      }
    >
      <span className="vx-win-ill" style={at(48, 36, 300, 116)}><DeviceFamily /></span>
      <span className="vx-win-ill" style={at(344, 61.5, 72, 72)}><CloudSync /></span>
      <ul className="vx-win-box vx-rows vx-platforms" style={at(422, 25, 94, 122)} title={cross ? `${cross.name} · ${cross.maturity}` : undefined}>
        {PLATFORMS.map((p, i) => {
          const isHost = !!p.os && p.os === host;
          const note = p.web ? t("scr.platforms.client") : isHost ? `${t("scr.platforms.host")} (${data.status?.hardware.arch ?? ""})` : t("scr.platforms.browser");
          return (
            <li key={p.key} className="vx-mrow" data-here={p.web || isHost} style={mid(0, ys[i] ?? 0, 94, 22.6)} title={note}>
              <span className="vx-mrow-icon" style={mid(13, 11.3, 15, 15)}><p.Icon size={13} strokeWidth={1.9} /></span>
              <span className="vx-mrow-name vx-center" style={mid(36, 11.3, 52, 14)}>{t(p.key)}</span>
              <span className="vx-sr">{note}</span>
            </li>
          );
        })}
      </ul>
    </ScreenWindow>
  );
}

/* ------------------------------------------------------------------ proactive */

export function ProactiveScreen({ data, actions }: ScreenProps) {
  const { t } = useI18n();
  const [verify, setVerify] = useState<{ ok: boolean; records: number } | "busy" | "error" | null>(null);
  const header: HeaderSpec = { y: 17.5, brand: 64, sep: 158, title: 169, logo: { x: 39.3, r: 10, kind: "hex" }, brandSize: 12.7 };
  const nav: NavSpec = {
    box: [10, 37, 93, 101], ys: [50, 76, 100.7, 126.7], h: 23, icon: 26, label: 46,
    items: [
      { key: "scr.proactive.proactive", Icon: IconTarget, active: true },
      { key: "scr.proactive.monitoring", Icon: IconPulse, onSelect: () => actions.open("performance") },
      { key: "scr.proactive.insights", Icon: IconEyeCircle },
      { key: "scr.proactive.suggestions", Icon: IconGlobe },
    ],
  };
  const s = data.status;
  const pending = data.approvals.filter((a) => a.status === "pending").length;
  const runVerify = async () => {
    setVerify("busy");
    try {
      setVerify(await api.get<{ ok: boolean; records: number }>("/guardian/audit/verify"));
    } catch {
      setVerify("error");
    }
  };
  const auditText =
    verify && typeof verify === "object"
      ? `${verify.records} ${t("scr.proactive.audit.body")} ${verify.ok ? t("guardian.intact") : t("guardian.broken")}`
      : s
        ? `${s.guardian.audit_records} ${t("scr.proactive.audit.body")} ${s.guardian.audit_ok ? t("guardian.intact") : t("guardian.broken")}`
        : "—";
  const cards = [
    {
      Icon: IconShield, title: t("scr.proactive.approvals"), body: `${pending} ${t("scr.proactive.approvals.body")}`,
      action: t("scr.proactive.review"), onClick: actions.openGuardian, w: 56,
    },
    {
      Icon: IconCalendar, title: t("guardian.audit"), body: verify === "error" ? t("error") : auditText,
      action: verify && typeof verify === "object" ? t("scr.proactive.verified") : t("scr.proactive.verify"), onClick: runVerify, w: 76, busy: verify === "busy",
    },
    {
      Icon: IconBolt, title: t("scr.proactive.load"),
      body: s?.metrics ? `CPU ${s.metrics.cpu_percent ?? "—"}% · ${t("system.memory")} ${s.metrics.mem_percent ?? "—"}%` : "—",
      action: t("scr.proactive.details"), onClick: () => actions.open("performance"), w: 51,
    },
  ];
  return (
    <ScreenWindow id="proactive" title="scr.proactive.title" header={header} nav={nav} onClose={actions.close}>
      <ul className="vx-win-box vx-cards" style={at(116, 32, 286, 107)}>
        {cards.map((c, i) => (
          <li key={c.title} className="vx-card" style={at(0, i * 35.7, 286, 35.7)}>
            <span className="vx-card-icon" style={mid(10, 17.8, 14, 14)}><c.Icon size={12.5} strokeWidth={2} /></span>
            <span className="vx-card-title" style={mid(36, 12.3, 170, 13)}>{c.title}</span>
            <span className="vx-card-body" style={mid(36, 24.6, 190, 12)} aria-live="polite">{c.body}</span>
            <button type="button" className="vx-card-btn" style={mid(275 - c.w, 18, c.w, 16.5)} onClick={c.onClick} disabled={c.busy}>
              {c.action}
            </button>
          </li>
        ))}
      </ul>
      <span className="vx-win-ill" style={at(421, 36, 68, 80)}><CalendarCheck /></span>
    </ScreenWindow>
  );
}

/* ------------------------------------------------------------------ performance */

function LoadRing({ value }: { value: number | null }) {
  const r = 41.6;
  const c = 2 * Math.PI * r;
  const f = value === null ? 0 : Math.max(0, Math.min(100, value)) / 100;
  return (
    <svg width="100" height="100" viewBox="0 0 100 100" aria-hidden className="vx-ill">
      <defs>
        <filter id="vx-ring-glow" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation="1.6" result="b" /><feMerge><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge></filter>
      </defs>
      <circle cx="50" cy="50" r="48" className="vx-pring-frame" />
      <circle cx="50" cy="50" r={r} className="vx-pring-track" strokeWidth="6.7" />
      <circle cx="50" cy="50" r={r} className="vx-pring-value" strokeWidth="6.7" strokeDasharray={`${c * f} ${c}`} transform="rotate(-90 50 50)" filter="url(#vx-ring-glow)" />
      {[0.003, 0.25, 0.62].map((g) => (
        <path key={g} d={`M${50 + Math.sin(g * 2 * Math.PI) * 37} ${50 - Math.cos(g * 2 * Math.PI) * 37}L${50 + Math.sin(g * 2 * Math.PI) * 46.5} ${50 - Math.cos(g * 2 * Math.PI) * 46.5}`} className="vx-pring-gap" strokeWidth="1.8" />
      ))}
    </svg>
  );
}

function HistoryChart({ samples }: { samples: (number | null)[] }) {
  const pts = samples.map((v, i) => [i, v] as const).filter((p): p is readonly [number, number] => p[1] !== null);
  const n = Math.max(1, samples.length - 1);
  const X = (i: number) => 14 + (i / n) * 176;
  const Y = (v: number) => 78 - (Math.max(0, Math.min(100, v)) / 100) * 66;
  const line = pts.map(([i, v], k) => `${k ? "L" : "M"}${X(i).toFixed(1)} ${Y(v).toFixed(1)}`).join("");
  return (
    <svg width="199" height="96" viewBox="0 0 199 96" aria-hidden className="vx-ill">
      <defs>
        <filter id="vx-chart-glow" x="-10%" y="-20%" width="120%" height="140%"><feGaussianBlur stdDeviation="1.1" result="b" /><feMerge><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge></filter>
      </defs>
      <g className="vx-chart-grid">
        {[12, 29, 45, 62].map((y) => <path key={y} d={`M14 ${y}H190`} />)}
        {[40, 66, 92, 118, 144, 170].map((x) => <path key={x} d={`M${x} 12V78`} />)}
      </g>
      <path d="M14 10V79H192" className="vx-chart-axis" />
      {[14, 40, 66, 92, 118, 144, 170].map((x) => <circle key={x} cx={x} cy="79" r="0.9" className="vx-chart-tick" />)}
      <path d={line} className="vx-chart-line" filter="url(#vx-chart-glow)" />
      {pts.map(([i, v]) => <circle key={i} cx={X(i)} cy={Y(v)} r="1.2" className="vx-chart-point" />)}
    </svg>
  );
}

export function PerformanceScreen({ data, actions }: ScreenProps) {
  const { t } = useI18n();
  const header: HeaderSpec = { y: 17, brand: 50, sep: 135, title: 147, logo: { x: 25, r: 10, kind: "hex" }, brandSize: 10.9 };
  const m = data.status?.metrics;
  const bars: { label: string; v: number | null | undefined }[] = [
    { label: "CPU", v: m?.cpu_percent },
    { label: "MEM", v: m?.mem_percent },
    { label: "GPU", v: m?.gpu_percent },
  ];
  const statusKey: MessageKey = data.level === "danger" && !data.status ? "status.offline" : data.level === "danger" ? "status.degraded" : "status.operational";
  return (
    <ScreenWindow
      id="performance"
      title="scr.performance.title"
      header={header}
      onClose={actions.close}
      head={
        <span className="vx-status-pill" style={at(365, 16, 103, 17)}>
          <span className="vx-dot" data-level={data.level} />
          {t(statusKey)}
        </span>
      }
    >
      <div className="vx-pring" style={mid(68.3 - 50, 86.7, 100, 100)}>
        <LoadRing value={m?.load_percent ?? null} />
        <span className="vx-pring-big">{m?.load_percent ?? "—"}{m?.load_percent != null && "%"}</span>
        <span className="vx-pring-small">{t("system.core_load")}</span>
      </div>
      {bars.map((b, i) => (
        <div key={b.label} className="vx-pbar" style={mid(132, 59.3 + i * 25, 130, 16)}>
          <span className="vx-pbar-label">{b.label}</span>
          <span className="vx-pbar-track" style={at(37, 5.6, 59, 4.8)}>
            <span style={{ width: `${b.v ?? 0}%` }} />
          </span>
          <span className="vx-pbar-value" style={at(104, 0, 30, 16)}>{b.v == null ? "—" : `${b.v}%`}</span>
        </div>
      ))}
      <div className="vx-win-box vx-chart" style={at(269, 41, 199, 96)} role="img" aria-label={t("scr.performance.history")}>
        <HistoryChart samples={data.status?.cpu_history ?? []} />
      </div>
    </ScreenWindow>
  );
}

/* ------------------------------------------------------------------ 3D explain */

const SUBJECTS: { key: MessageKey; Icon: typeof IconHeart }[] = [
  { key: "scr.explain.biology", Icon: IconHeart },
  { key: "scr.explain.physics", Icon: IconAtom },
  { key: "scr.explain.chemistry", Icon: IconFlask },
  { key: "scr.explain.engineering", Icon: IconSpark },
  { key: "scr.explain.astronomy", Icon: IconPlanet },
  { key: "scr.explain.mathematics", Icon: IconSigma },
];
const CHIP_X: [number, number][] = [[25, 95], [132, 84], [226, 92], [328, 94], [430, 94], [535, 105]];
const MODES: MessageKey[] = ["scr.explain.overview", "scr.explain.model", "scr.explain.animation", "scr.explain.explanation"];

export function Explain3dScreen({ data, actions }: ScreenProps) {
  const { t } = useI18n();
  const header: HeaderSpec = { y: 15, brand: 60, sep: 160, title: 168, logo: { x: 35, r: 9.3, kind: "new" }, brandSize: 13.9, gear: 637 };
  const nav: NavSpec = {
    box: [14, 39, 94, 139], ys: [52.3, 81, 109.3, 136.7, 164.7], h: 23, icon: 30, label: 50,
    items: [
      { key: "scr.explain.explain", Icon: IconCube, active: true },
      { key: "scr.explain.simulation", Icon: IconFrame },
      { key: "scr.explain.interactive", Icon: IconHand },
      { key: "scr.explain.experiments", Icon: IconFlask },
      { key: "scr.explain.library", Icon: IconBox },
    ],
  };
  const cap = capById(data.caps, "explain.interactive3d") ?? capById(data.caps, "hud.explain3d");
  const planned = `— ${t("planned")}`;
  return (
    <ScreenWindow id="explain3d" title="scr.explain.title" header={header} nav={nav} onClose={actions.close}>
      <div className="vx-viewer" style={at(122, 40, 378, 227)} title={cap ? `${cap.name} · ${t("phase")} ${cap.phase} · ${cap.maturity}` : undefined}>
        <HoloStand />
        <span className="vx-viewer-empty">{t("scr.explain.viewer")}</span>
      </div>
      {MODES.map((k, i) => (
        <button key={k} type="button" className="vx-mode" data-selected={i === 1 || undefined} disabled style={at(542, 37 + i * 27, 105, 21)} title={`${t(k)} ${planned}`}>
          {t(k)}
        </button>
      ))}
      <div className="vx-info-card" style={at(508, 145, 139, 113)}>
        <h3>{t("scr.explain.card")}</h3>
        <p>{t("scr.explain.card.body").replace("{phase}", String(cap?.phase ?? 10))}</p>
        <div className="vx-info-icons">
          {[IconLayers, IconEye, IconTarget, IconChecklist].map((I, i) => <I key={i} size={11} strokeWidth={2} />)}
        </div>
      </div>
      <div className="vx-playbar" style={at(40, 268, 588, 27)}>
        <button type="button" disabled style={mid(25, 13.5, 14, 14)} aria-label={`${t("scr.explain.play")} ${planned}`} title={`${t("scr.explain.play")} ${planned}`}><IconPlay size={12} strokeWidth={2} /></button>
        <span className="vx-play-time" style={mid(62, 13.5, 70, 13)}>00:00 / 00:00</span>
        <span className="vx-play-track" style={mid(142, 13.5, 331, 3)}><span /></span>
        <span className="vx-play-speed" style={mid(486, 13.5, 30, 13)} title={t("scr.explain.speed")}>1.0x</span>
        <span className="vx-play-icon" style={mid(530, 13.5, 13, 13)}><IconCube size={12} strokeWidth={2} /></span>
        <button type="button" disabled style={mid(565, 13.5, 13, 13)} aria-label={`${t("scr.explain.fullscreen")} ${planned}`} title={`${t("scr.explain.fullscreen")} ${planned}`}><IconFrame size={12} strokeWidth={2} /></button>
      </div>
      <div className="vx-chips" role="group" aria-label={t("scr.explain.title")}>
        {SUBJECTS.map((s, i) => {
          const [x, w] = CHIP_X[i] ?? [0, 90];
          return (
            <button key={s.key} type="button" className="vx-chip" data-selected={i === 0 || undefined} disabled style={at(x, 303, w, 25)} title={`${t(s.key)} ${planned}`}>
              <s.Icon size={11.5} strokeWidth={2} />
              <span>{t(s.key)}</span>
            </button>
          );
        })}
      </div>
    </ScreenWindow>
  );
}

