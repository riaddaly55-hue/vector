import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/** An undefined custom property silently drops its declaration (an invisible chart line, a class
 * in the wrong colour), so every `var(--vx-…)` without a fallback must be defined somewhere. */
const files = (dir: string): string[] =>
  readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? files(join(dir, e.name)) : /\.(css|tsx?)$/.test(e.name) && !/\.test\./.test(e.name) ? [join(dir, e.name)] : []);

describe("design tokens", () => {
  it("uses no undefined --vx token", () => {
    const src = files(join(process.cwd(), "src")).map((f) => ({ f, s: readFileSync(f, "utf8") }));
    // definitions: `--vx-a: …` in CSS, or `"--vx-a": …` / setProperty("--vx-a", …) in code
    const defined = new Set(src.flatMap(({ s }) => [...s.matchAll(/(--vx-[a-z0-9-]+)["'`]?\]?\s*[:,]/gi)].map((m) => m[1])));
    const missing = src.flatMap(({ f, s }) => [...s.matchAll(/var\((--vx-[a-z0-9-]+)\)/gi)].filter((m) => !defined.has(m[1])).map((m) => `${f.split("/src/")[1]}: ${m[1]}`));
    expect([...new Set(missing)]).toEqual([]);
  });
});
