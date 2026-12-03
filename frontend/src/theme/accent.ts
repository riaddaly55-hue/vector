/**
 * Accent theme (Settings > Appearance). The default cyan comes from tokens.css; another accent
 * overrides the accent custom properties on <html> and tints the Energy Core. Persisted locally.
 */
export const DEFAULT_ACCENT = "#63e8f3";
const KEY = "vector.accent";

/** Theme orbs of the reference settings screen. */
export const THEMES = [
  { id: "cyan", hex: DEFAULT_ACCENT },
  { id: "violet", hex: "#a27bff" },
  { id: "gold", hex: "#f2c14e" },
  { id: "red", hex: "#ff4d5e" },
] as const;

/** Accent colour dots of the reference settings screen (sampled from the design sheet). */
export const ACCENT_SWATCHES = ["#2ad8ec", "#2f9bff", "#7b5cff", "#d14cff", "#ff4fa3", "#ffb547", "#ffd23f"] as const;

const isHex = (v: string | null): v is string => !!v && /^#[0-9a-f]{6}$/i.test(v);

export function storedAccent(): string {
  try {
    const v = localStorage.getItem(KEY);
    return isHex(v) ? v.toLowerCase() : DEFAULT_ACCENT;
  } catch {
    return DEFAULT_ACCENT;
  }
}

const rgb = (hex: string) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)) as [number, number, number];
export const mixHex = (hex: string, to: string, k: number) => {
  const a = rgb(hex), b = rgb(to);
  return "#" + a.map((v, i) => Math.round(v + ((b[i] ?? 0) - v) * k).toString(16).padStart(2, "0")).join("");
};
const rgba = (hex: string, a: number) => `rgba(${rgb(hex).join(", ")}, ${a})`;

const PROPS = ["--vx-accent", "--vx-accent-bright", "--vx-accent-glow", "--vx-panel-border-lit"] as const;

/** Apply (and persist) an accent. The default accent clears the overrides. */
export function applyAccent(hex: string, persist = true) {
  if (!isHex(hex)) return;
  const style = document.documentElement.style;
  if (hex.toLowerCase() === DEFAULT_ACCENT) {
    for (const p of PROPS) style.removeProperty(p);
  } else {
    style.setProperty("--vx-accent", hex);
    style.setProperty("--vx-accent-bright", mixHex(hex, "#ffffff", 0.25));
    style.setProperty("--vx-accent-glow", rgba(hex, 0.45));
    style.setProperty("--vx-panel-border-lit", rgba(hex, 0.2));
  }
  if (persist) {
    try {
      localStorage.setItem(KEY, hex.toLowerCase());
    } catch {
      /* storage unavailable: the accent still applies for this session */
    }
  }
}

/** Core rendering quality chosen in Settings > Appearance > Core Style ("auto" = recommended). */
export type CoreTierSetting = "auto" | "ultra" | "balanced" | "low" | "static";
export const CORE_TIERS: CoreTierSetting[] = ["auto", "ultra", "balanced", "low", "static"];
const TIER_KEY = "vector.coreTier";
export function storedCoreTier(): CoreTierSetting {
  try {
    const v = localStorage.getItem(TIER_KEY);
    return (CORE_TIERS as string[]).includes(v ?? "") ? (v as CoreTierSetting) : "auto";
  } catch {
    return "auto";
  }
}
export function saveCoreTier(v: CoreTierSetting) {
  try {
    localStorage.setItem(TIER_KEY, v);
  } catch {
    /* ignore */
  }
}
