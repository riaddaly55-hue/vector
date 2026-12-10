/**
 * Accent (Settings > Appearance). The official V.E.C.T.O.R. gold is the default and lives in tokens.css;
 * every other choice is a warm variation of the same identity, so no setting can bring back the retired
 * cyan look (docs/design/vector-design-system.md). Only the two base accent properties are set: every
 * derived accent token (glow, line, soft fill) is a color-mix() of them in tokens.css.
 *
 * The accent changes interface chrome only. The Orb is the unmodified official art and reads no accent
 * (docs/orb-identity-and-motion-spec.md, I-2). Persisted per browser; a stored value that is not one of
 * the offered accents (for example the retired cyan default) is ignored and removed.
 */
export const DEFAULT_ACCENT = "#dca43c";
const KEY = "vector.accent";

/** Theme presets: the official gold and three warm variations. */
export const THEMES = [
  { id: "gold", hex: DEFAULT_ACCENT },
  { id: "amber", hex: "#ffc24d" },
  { id: "ember", hex: "#ef792f" },
  { id: "platinum", hex: "#d9d4cc" },
] as const;

/** Accent swatches: gold, light gold, amber, champagne, the Orb's orange, copper and platinum. */
export const ACCENT_SWATCHES = ["#dca43c", "#f0c060", "#ffc24d", "#ffe08a", "#ef792f", "#d2643a", "#d9d4cc"] as const;

const OFFERED: ReadonlySet<string> = new Set([...THEMES.map((t) => t.hex), ...ACCENT_SWATCHES]);

/** True for an accent this build offers (lower-case #rrggbb). */
export const isOfferedAccent = (v: string | null | undefined): v is string => !!v && OFFERED.has(v.toLowerCase());

export function storedAccent(): string {
  try {
    const v = localStorage.getItem(KEY);
    if (isOfferedAccent(v)) return v.toLowerCase();
    if (v !== null) localStorage.removeItem(KEY); // retired or unknown accent: back to the official gold
    return DEFAULT_ACCENT;
  } catch {
    return DEFAULT_ACCENT;
  }
}

const rgb = (hex: string) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)) as [number, number, number];
export const mixHex = (hex: string, to: string, k: number) => {
  const a = rgb(hex), b = rgb(to);
  return "#" + a.map((v, i) => Math.round(v + ((b[i] ?? 0) - v) * k).toString(16).padStart(2, "0")).join("");
};

const PROPS = ["--vx-accent", "--vx-accent-bright"] as const;

/** Apply (and persist) an offered accent. The default accent clears the overrides; anything else is ignored. */
export function applyAccent(hex: string, persist = true) {
  if (!isOfferedAccent(hex)) return;
  const value = hex.toLowerCase();
  const style = document.documentElement.style;
  if (value === DEFAULT_ACCENT) {
    for (const p of PROPS) style.removeProperty(p);
  } else {
    style.setProperty("--vx-accent", value);
    style.setProperty("--vx-accent-bright", mixHex(value, "#ffffff", 0.25));
  }
  if (persist) {
    try {
      localStorage.setItem(KEY, value);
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
