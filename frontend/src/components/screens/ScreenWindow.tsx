import type { ComponentType, CSSProperties, ReactNode } from "react";
import { useI18n } from "../../i18n/I18n";
import type { MessageKey } from "../../i18n/messages";
import { IconClose, IconGear } from "../icons";
import { IconSearch } from "./screenIcons";
import { SHEET_FRAMES, type ScreenId } from "./types";

export type SIcon = ComponentType<{ size?: number; strokeWidth?: number }>;

/**
 * Absolute position in window px (measured on the design sheet). inset-inline-start, so an
 * Arabic (RTL) window is the mirror image of the English one.
 */
export const at = (x: number, y: number, w?: number, h?: number): CSSProperties => ({ insetInlineStart: x, top: y, width: w, height: h });
/** Box whose vertical centre is y. */
export const mid = (x: number, y: number, w: number | undefined, h: number): CSSProperties => at(x, y - h / 2, w, h);

export type LogoKind = "ring" | "new" | "dot" | "hex" | "disc";

export interface HeaderSpec {
  /** vertical centre of the header row */
  y: number;
  brand: number;
  sep: number;
  title: number;
  logo?: { x: number; r: number; kind: LogoKind };
  brandSize?: number;
  titleSize?: number;
  /** x centres of the header icons; close falls back to a host-level button when absent */
  search?: number;
  close?: number;
  gear?: number;
  iconY?: number;
}

export interface NavItem {
  key: MessageKey;
  Icon: SIcon;
  /** Opens another screen / drawer, or switches a real tab. Items without it are planned. */
  onSelect?: () => void;
  active?: boolean;
}

export interface NavSpec {
  /** nav column box [x, y, w, h] */
  box: [number, number, number, number];
  items: NavItem[];
  /** vertical centre of each item */
  ys: number[];
  /** item height */
  h: number;
  /** icon centre x and label start x */
  icon: number;
  label: number;
  /** each item drawn as its own box (Settings) instead of rows in one box */
  separate?: boolean;
}

function Logo({ kind, r }: { kind: LogoKind; r: number }) {
  const s = r * 2 + 4;
  const c = s / 2;
  if (kind === "new") {
    return (
      <svg width={s} height={s} viewBox={`0 0 ${s} ${s}`} aria-hidden>
        <circle cx={c} cy={c} r={r} fill="url(#vx-logo-violet)" stroke="#b48cff" strokeWidth="1" />
        <circle cx={c} cy={c} r={r - 2.2} fill="none" stroke="rgba(230,215,255,0.55)" strokeWidth="0.6" />
        <text x={c} y={c + r * 0.22} textAnchor="middle" fontSize={r * 0.62} fontWeight="700" fill="#efe6ff" letterSpacing="-0.02em">NEW</text>
        <defs>
          <radialGradient id="vx-logo-violet">
            <stop offset="0" stopColor="#7a4ee0" />
            <stop offset="1" stopColor="#3a1c7a" />
          </radialGradient>
        </defs>
      </svg>
    );
  }
  if (kind === "dot") {
    return <svg width={s} height={s} viewBox={`0 0 ${s} ${s}`} aria-hidden><circle cx={c} cy={c} r={r} fill="var(--vx-accent)" /></svg>;
  }
  if (kind === "disc") {
    return (
      <svg width={s} height={s} viewBox={`0 0 ${s} ${s}`} aria-hidden>
        <circle cx={c} cy={c} r={r} fill="#1a8fe0" stroke="#7fe3ff" strokeWidth="1" />
        <circle cx={c} cy={c} r={r * 0.45} fill="none" stroke="#e9fbff" strokeWidth="1" />
      </svg>
    );
  }
  if (kind === "hex") {
    const pts = Array.from({ length: 6 }, (_, i) => {
      const a = (Math.PI / 3) * i - Math.PI / 2;
      return `${(c + r * Math.cos(a)).toFixed(2)},${(c + r * Math.sin(a)).toFixed(2)}`;
    }).join(" ");
    return (
      <svg width={s} height={s} viewBox={`0 0 ${s} ${s}`} aria-hidden>
        <polygon points={pts} fill="rgba(0,70,90,0.6)" stroke="var(--vx-accent)" strokeWidth="1.1" />
        <path d={`M${c} ${c - r * 0.5}l${r * 0.32} ${r * 0.5}-${r * 0.32} ${r * 0.5}-${r * 0.32}-${r * 0.5}z`} fill="var(--vx-accent-bright)" />
      </svg>
    );
  }
  return (
    <svg width={s} height={s} viewBox={`0 0 ${s} ${s}`} aria-hidden>
      <circle cx={c} cy={c} r={r} fill="rgba(0,60,80,0.5)" stroke="var(--vx-accent)" strokeWidth="1.4" />
      <circle cx={c} cy={c} r={r * 0.42} fill="none" stroke="var(--vx-accent-bright)" strokeWidth="1.1" />
    </svg>
  );
}

function Nav({ spec, label }: { spec: NavSpec; label: string }) {
  const { t } = useI18n();
  const [x, y, w, h] = spec.box;
  return (
    <nav className="vx-win-nav" data-separate={spec.separate || undefined} style={at(x, y, w, h)} aria-label={label}>
      {spec.items.map((it, i) => {
        const yc = (spec.ys[i] ?? 0) - y;
        const planned = !it.onSelect && !it.active;
        return (
          <button
            key={it.key}
            type="button"
            className="vx-win-tab"
            aria-current={it.active ? "true" : undefined}
            disabled={planned}
            title={planned ? `${t(it.key)} — ${t("planned")}` : undefined}
            onClick={it.active ? undefined : it.onSelect}
            style={{ top: yc - spec.h / 2, height: spec.h }}
          >
            <span className="vx-win-tab-icon" style={{ insetInlineStart: spec.icon - x - 2 - 5.5 }}>
              <it.Icon size={11} strokeWidth={2} />
            </span>
            <span className="vx-win-tab-label" style={{ insetInlineStart: spec.label - x - 2 }}>{t(it.key)}</span>
          </button>
        );
      })}
    </nav>
  );
}

interface WindowProps {
  id: ScreenId;
  title: MessageKey;
  header: HeaderSpec;
  nav?: NavSpec;
  theme?: "violet";
  onClose: () => void;
  /** extra header content (status pill, slanted header line) */
  head?: ReactNode;
  children: ReactNode;
}

/** The common window frame of the design-sheet screens: header, optional nav column, content. */
export function ScreenWindow({ id, title, header, nav, theme, onClose, head, children }: WindowProps) {
  const { t } = useI18n();
  const f = SHEET_FRAMES[id];
  const iy = header.iconY ?? header.y;
  return (
    <section
      className="vx-win"
      data-screen={id}
      data-theme={theme}
      role="dialog"
      aria-modal="true"
      aria-label={t(title)}
      tabIndex={-1}
      style={{ width: f.w, height: f.h }}
    >
      <header className="vx-win-head">
        {header.logo && (
          <span className="vx-win-logo" style={mid(header.logo.x - header.logo.r - 2, header.y, header.logo.r * 2 + 4, header.logo.r * 2 + 4)}>
            <Logo kind={header.logo.kind} r={header.logo.r} />
          </span>
        )}
        <span className="vx-win-brand" style={{ ...mid(header.brand, header.y, undefined, 14), fontSize: header.brandSize }} aria-hidden>
          V.E.C.T.O.R.
        </span>
        <span className="vx-win-sep" style={mid(header.sep, header.y, 1, 9)} />
        <h2 className="vx-win-title" style={{ ...mid(header.title, header.y, undefined, 16), fontSize: header.titleSize }}>{t(title)}</h2>
        {header.gear !== undefined && (
          <button type="button" className="vx-win-icon" data-boxed disabled title={`${t("top.settings")} — ${t("planned")}`} aria-label={`${t("top.settings")} — ${t("planned")}`} style={mid(header.gear - 6, iy, 12, 12)}>
            <IconGear size={8} strokeWidth={2.2} />
          </button>
        )}
        {header.search !== undefined && (
          <button type="button" className="vx-win-icon" disabled title={`${t("scr.search")} — ${t("planned")}`} aria-label={`${t("scr.search")} — ${t("planned")}`} style={mid(header.search - 6, iy, 12, 12)}>
            <IconSearch size={10.5} strokeWidth={2.3} />
          </button>
        )}
        {header.close !== undefined && (
          <button type="button" className="vx-win-icon vx-win-close" onClick={onClose} aria-label={t("close")} title={t("close")} style={mid(header.close - 6, iy, 12, 12)}>
            <IconClose size={10.5} strokeWidth={2.3} />
          </button>
        )}
        {head}
      </header>
      {nav && <Nav spec={nav} label={t(title)} />}
      {children}
    </section>
  );
}

/** True when the window shows its own close button (otherwise the host adds one). */
export const hasOwnClose = (h: HeaderSpec) => h.close !== undefined;
