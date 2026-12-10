import type { ComponentType, CSSProperties, ReactNode } from "react";
import { useI18n } from "../../i18n/I18n";
import type { MessageKey } from "../../i18n/messages";
import { IconClose, IconGear } from "../icons";
import { Frame } from "../ui/Frame";
import { Wordmark } from "../ui/Wordmark";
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

/**
 * Header emblems of the sheet windows, drawn in the accent (they follow Settings > Appearance). "new" marks
 * a window whose feature is planned; the others only vary the emblem's shape.
 */
function Logo({ kind, r }: { kind: LogoKind; r: number }) {
  const s = r * 2 + 4;
  const c = s / 2;
  if (kind === "new") {
    return (
      <svg width={s} height={s} viewBox={`0 0 ${s} ${s}`} aria-hidden className="vx-win-emblem">
        <circle cx={c} cy={c} r={r} className="vx-emblem-fill" stroke="var(--vx-accent)" strokeWidth="1" />
        <circle cx={c} cy={c} r={r - 2.2} fill="none" stroke="var(--vx-accent-line)" strokeWidth="0.6" />
        <text x={c} y={c + r * 0.22} textAnchor="middle" fontSize={r * 0.62} fontWeight="700" fill="var(--vx-accent-hot)" letterSpacing="-0.02em">NEW</text>
      </svg>
    );
  }
  if (kind === "dot") {
    return <svg width={s} height={s} viewBox={`0 0 ${s} ${s}`} aria-hidden><circle cx={c} cy={c} r={r} fill="var(--vx-accent)" /></svg>;
  }
  if (kind === "disc") {
    return (
      <svg width={s} height={s} viewBox={`0 0 ${s} ${s}`} aria-hidden className="vx-win-emblem">
        <circle cx={c} cy={c} r={r} className="vx-emblem-fill" stroke="var(--vx-accent)" strokeWidth="1" />
        <circle cx={c} cy={c} r={r * 0.45} fill="none" stroke="var(--vx-accent-hot)" strokeWidth="1" />
      </svg>
    );
  }
  if (kind === "hex") {
    const pts = Array.from({ length: 6 }, (_, i) => {
      const a = (Math.PI / 3) * i - Math.PI / 2;
      return `${(c + r * Math.cos(a)).toFixed(2)},${(c + r * Math.sin(a)).toFixed(2)}`;
    }).join(" ");
    return (
      <svg width={s} height={s} viewBox={`0 0 ${s} ${s}`} aria-hidden className="vx-win-emblem">
        <polygon points={pts} fill="var(--vx-accent-faint)" stroke="var(--vx-accent)" strokeWidth="1.1" />
        <path d={`M${c} ${c - r * 0.5}l${r * 0.32} ${r * 0.5}-${r * 0.32} ${r * 0.5}-${r * 0.32}-${r * 0.5}z`} fill="var(--vx-accent-bright)" />
      </svg>
    );
  }
  return (
    <svg width={s} height={s} viewBox={`0 0 ${s} ${s}`} aria-hidden className="vx-win-emblem">
      <circle cx={c} cy={c} r={r} fill="var(--vx-accent-faint)" stroke="var(--vx-accent)" strokeWidth="1.4" />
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
  onClose: () => void;
  /** extra header content (status pill, slanted header line) */
  head?: ReactNode;
  children: ReactNode;
}

/** Chamfer of a sheet window, window px (ScreenHost shows windows at up to twice this size). */
export const WINDOW_CUT = 7;
/** Frame stroke of a sheet window, window px: a hairline once the host scales the window up. */
export const WINDOW_STROKE = 0.6;

/**
 * The common window of the design-sheet screens: the V.E.C.T.O.R. frame (black glass, hairline chamfered
 * outline, gold accent line), header, optional nav column, content.
 */
export function ScreenWindow({ id, title, header, nav, onClose, head, children }: WindowProps) {
  const { t } = useI18n();
  const f = SHEET_FRAMES[id];
  const iy = header.iconY ?? header.y;
  return (
    <section
      className="vx-win vx-framed"
      data-screen={id}
      role="dialog"
      aria-modal="true"
      aria-label={t(title)}
      tabIndex={-1}
      style={{ width: f.w, height: f.h }}
    >
      <Frame w={f.w} h={f.h} cut={WINDOW_CUT} stroke={WINDOW_STROKE} tone="window" accent={Math.round(f.w * 0.36)} />
      <header className="vx-win-head">
        {header.logo && (
          <span className="vx-win-logo" style={mid(header.logo.x - header.logo.r - 2, header.y, header.logo.r * 2 + 4, header.logo.r * 2 + 4)}>
            <Logo kind={header.logo.kind} r={header.logo.r} />
          </span>
        )}
        <span className="vx-win-brand" style={{ ...mid(header.brand, header.y, undefined, 14), fontSize: header.brandSize }} aria-hidden>
          <Wordmark />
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
