/**
 * The V.E.C.T.O.R. identity guard (docs/design/vector-design-system.md). Every colour written anywhere in
 * the interface sources must be neutral (black, white, grey) or warm (gold, amber, orange, ember, red):
 * the retired cyan/teal, blue, violet and green looks cannot come back through a stylesheet, an SVG
 * attribute or a component constant. Tests are not scanned: they hold retired values on purpose, to prove
 * that a stored one is dropped.
 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { ACCENT_SWATCHES, applyAccent, DEFAULT_ACCENT, isOfferedAccent, mixHex, storedAccent, THEMES } from "../theme/accent";
import { BRAND } from "../theme/tokens";

// (a literal `new URL("..", import.meta.url)` would be rewritten by Vite's asset handling)
const SRC = join(dirname(fileURLToPath(import.meta.url)), "..");

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return name === "test" ? [] : sources(path);
    return /\.(css|ts|tsx)$/.test(name) ? [path] : [];
  });
}

const HEX = /#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4})\b/g;
const RGB = /rgba?\(\s*([0-9.]+)[\s,]+([0-9.]+)[\s,]+([0-9.]+)/g;
/** CSS named colours with a cool hue (or green), which the hex/rgb scan would not see. */
const COOL_NAMES =
  /\b(cyan|aqua|teal|turquoise|aquamarine|blue|navy|azure|skyblue|steelblue|dodgerblue|royalblue|cornflowerblue|cadetblue|lightblue|powderblue|darkcyan|lightcyan|violet|purple|indigo|magenta|fuchsia|orchid|plum|lavender|green|lime|olive|seagreen|chartreuse)\b/gi;

function rgbOf(literal: string, m?: RegExpExecArray): [number, number, number] {
  if (literal.startsWith("#")) {
    let h = literal.slice(1);
    if (h.length <= 4) h = [...h.slice(0, 3)].map((c) => c + c).join("");
    return [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16)) as [number, number, number];
  }
  return [Number(m?.[1]), Number(m?.[2]), Number(m?.[3])];
}

/** Hue in degrees and chroma (0..1) of an sRGB colour. */
export function hueChroma([r, g, b]: [number, number, number]) {
  const mx = Math.max(r, g, b), mn = Math.min(r, g, b);
  const c = (mx - mn) / 255;
  if (mx === mn) return { hue: 0, chroma: 0 };
  let h = mx === r ? ((g - b) / (mx - mn)) % 6 : mx === g ? (b - r) / (mx - mn) + 2 : (r - g) / (mx - mn) + 4;
  h *= 60;
  if (h < 0) h += 360;
  return { hue: h, chroma: c };
}

/** Neutral (chroma under 0.03) or warm (hue 0–65° or 335–360°). */
export const onBrand = (rgb: [number, number, number]) => {
  const { hue, chroma } = hueChroma(rgb);
  return chroma < 0.03 || hue <= 65 || hue >= 335;
};

const stripCssComments = (text: string) => text.replace(/\/\*[\s\S]*?\*\//g, "");

describe("V.E.C.T.O.R. colour identity", () => {
  const files = sources(SRC);

  it("scans the whole interface", () => {
    const rel = files.map((f) => relative(SRC, f));
    for (const f of ["theme/tokens.css", "theme/components.css", "theme/global.css", "theme/screens.css", "components/screens/illustrations.tsx", "components/home/ClockWidget.tsx"]) {
      expect(rel).toContain(f);
    }
  });

  it("has no cool or green colour literal in any stylesheet or component", () => {
    const off: string[] = [];
    for (const file of files) {
      const text = readFileSync(file, "utf8");
      const lines = text.split("\n");
      lines.forEach((line, i) => {
        for (const m of line.matchAll(HEX)) {
          if (!onBrand(rgbOf(m[0]))) off.push(`${relative(SRC, file)}:${i + 1} ${m[0]}`);
        }
        for (const m of line.matchAll(RGB)) {
          if (!onBrand(rgbOf(m[0], m as RegExpExecArray))) off.push(`${relative(SRC, file)}:${i + 1} ${m[0]})`);
        }
        if (/\bhsla?\(/.test(line)) off.push(`${relative(SRC, file)}:${i + 1} hsl() is not used by the design system`);
      });
      if (file.endsWith(".css")) {
        for (const m of stripCssComments(text).matchAll(COOL_NAMES)) off.push(`${relative(SRC, file)} named colour ${m[0]}`);
      } else {
        for (const m of text.matchAll(/(?:fill|stroke|stopColor|color|background)=["'](\w+)["']/g)) {
          if (COOL_NAMES.test(m[1] ?? "")) off.push(`${relative(SRC, file)} named colour ${m[1]}`);
          COOL_NAMES.lastIndex = 0;
        }
      }
    }
    expect(off).toEqual([]);
  });

  it("classifies the retired looks as off-brand and the official palette as on-brand", () => {
    for (const cool of ["#63e8f3", "#2ad8ec", "#0e9ec0", "#a27bff", "#2f9bff", "#5fd6b0", "#3fe08a", "#5d6b78"]) expect(onBrand(rgbOf(cool))).toBe(false);
    for (const warm of [...Object.values(BRAND), "#000000", "#ffffff", "#cecece", "#ff5b4d", "#ff8a3d"]) expect(onBrand(rgbOf(warm))).toBe(true);
  });

  it("keeps the palette constants in step with tokens.css", () => {
    const css = readFileSync(join(SRC, "theme/tokens.css"), "utf8");
    for (const [key, hex] of Object.entries(BRAND)) {
      const name = `--vx-${key.replace(/(\d+)$/, "-$1")}`;
      expect(css, name).toMatch(new RegExp(`${name}:\\s*${hex};`, "i"));
    }
    expect(DEFAULT_ACCENT).toBe(BRAND.gold400);
    expect(css).toMatch(/--vx-accent:\s*var\(--vx-gold-400\);/);
  });

  it("offers only warm or neutral accents", () => {
    for (const hex of [...THEMES.map((t) => t.hex), ...ACCENT_SWATCHES]) {
      expect(onBrand(rgbOf(hex)), hex).toBe(true);
      expect(onBrand(rgbOf(mixHex(hex, "#ffffff", 0.25))), `${hex} bright`).toBe(true);
    }
  });

  it("never lets the Orb read the accent or any interface colour", () => {
    const orb = sources(join(SRC, "orb"));
    expect(orb.length).toBeGreaterThan(0);
    for (const file of orb) {
      const text = readFileSync(file, "utf8");
      expect(text, relative(SRC, file)).not.toMatch(/--vx-|theme\/accent|theme\/tokens/);
    }
  });
});

describe("accent setting", () => {
  afterEach(() => {
    localStorage.clear();
    document.documentElement.removeAttribute("style");
  });

  it("ignores an accent the design system does not offer", () => {
    expect(isOfferedAccent("#63e8f3")).toBe(false);
    applyAccent("#63e8f3");
    expect(document.documentElement.style.getPropertyValue("--vx-accent")).toBe("");
    expect(localStorage.getItem("vector.accent")).toBeNull();
  });

  it("sets only the two base properties for a warm accent and clears them for the official gold", () => {
    applyAccent("#EF792F");
    const style = document.documentElement.style;
    expect(style.getPropertyValue("--vx-accent")).toBe("#ef792f");
    expect(style.getPropertyValue("--vx-accent-bright")).toBe(mixHex("#ef792f", "#ffffff", 0.25));
    expect(style.getPropertyValue("--vx-accent-glow")).toBe("");
    expect(localStorage.getItem("vector.accent")).toBe("#ef792f");
    applyAccent(DEFAULT_ACCENT);
    expect(style.getPropertyValue("--vx-accent")).toBe("");
    expect(style.getPropertyValue("--vx-accent-bright")).toBe("");
  });

  it("drops a stored retired accent and falls back to the official gold", () => {
    localStorage.setItem("vector.accent", "#a27bff");
    expect(storedAccent()).toBe(DEFAULT_ACCENT);
    expect(localStorage.getItem("vector.accent")).toBeNull();
    localStorage.setItem("vector.accent", "#FFC24D");
    expect(storedAccent()).toBe("#ffc24d");
  });
});
