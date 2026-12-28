/**
 * Light mode: one switch that every 3D view and the page follow, for laptops without a strong graphics card.
 * "auto" (the default) starts light on a small machine and turns light when pictures come too slowly; it
 * never turns back by itself, so nothing flickers between two looks. The owner's choice ("light" or "full")
 * always wins and is kept in this browser. No React here: a new interface can use it as it is.
 */
export type PowerSetting = "auto" | "light" | "full";
export interface Machine { cores?: number; memoryGb?: number; chromeOs?: boolean; software?: boolean }

const KEY = "vector.power";
/** pictures that take longer than this (ms) are slow; this many of the last WINDOW make the mode light */
const SLOW_MS = 55, WINDOW = 40, SLOW_COUNT = 24;

/** Small: at most four cores or 4 GB, a Chromebook, or graphics drawn by the processor. */
export function isWeak(m: Machine): boolean {
  return m.software === true || m.chromeOs === true || (m.cores !== undefined && m.cores <= 4) || (m.memoryGb !== undefined && m.memoryGb <= 4);
}

export function thisMachine(): Machine {
  if (typeof navigator === "undefined") return {};
  const nav = navigator as Navigator & { deviceMemory?: number; userAgentData?: { platform?: string } };
  return { cores: nav.hardwareConcurrency, memoryGb: nav.deviceMemory, chromeOs: nav.userAgentData?.platform === "Chrome OS" || /\bCrOS\b/.test(nav.userAgent) };
}

const stored = (): PowerSetting => {
  try {
    const v = localStorage.getItem(KEY);
    return v === "light" || v === "full" ? v : "auto";
  } catch {
    return "auto";
  }
};

export class Power {
  private listeners = new Set<() => void>();
  private slow: boolean[] = [];
  private autoLight: boolean;
  /** why "auto" is light: the machine itself, or slow pictures; null while it is not */
  reason: "machine" | "slow" | null;

  constructor(private choice: PowerSetting = stored(), machine: Machine = thisMachine()) {
    this.autoLight = isWeak(machine);
    this.reason = this.autoLight ? "machine" : null;
  }

  get setting(): PowerSetting { return this.choice; }
  get light(): boolean { return this.choice === "auto" ? this.autoLight : this.choice === "light"; }
  /** device pixels per CSS pixel for a 3D view */
  get pixelRatio(): number { return this.light ? 1 : Math.min(window.devicePixelRatio || 1, 2); }

  set(choice: PowerSetting): void {
    const was = this.light;
    this.choice = choice;
    try {
      if (choice === "auto") localStorage.removeItem(KEY);
      else localStorage.setItem(KEY, choice);
    } catch { /* this session only */ }
    this.told(was);
  }

  /** A view found out that the processor draws its graphics. */
  software(): void {
    if (this.autoLight) return;
    const was = this.light;
    this.autoLight = true;
    this.reason = "machine";
    this.told(was);
  }

  /** The time between two pictures of a moving view, ms. Pauses (over a second) are not counted. */
  sample(ms: number): void {
    if (this.choice !== "auto" || this.autoLight || !(ms > 0) || ms > 1000) return;
    this.slow.push(ms > SLOW_MS);
    if (this.slow.length > WINDOW) this.slow.shift();
    if (this.slow.filter(Boolean).length < SLOW_COUNT) return;
    this.autoLight = true;
    this.reason = "slow";
    this.told(false);
  }

  subscribe = (fn: () => void): (() => void) => {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  };

  private told(was: boolean): void {
    this.mark();
    if (was !== this.light) for (const fn of [...this.listeners]) fn();
  }

  /** The page's own effects (blur behind panels) follow through an attribute; see theme/global.css. */
  mark(): void {
    if (typeof document !== "undefined") document.documentElement.toggleAttribute("data-light", this.light);
  }
}

export const power = new Power();
