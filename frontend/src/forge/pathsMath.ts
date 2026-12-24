/** ``paths.json`` of ``forge.slice`` and ``forge.mill``: lines by kind on every level. */
export interface PathsData {
  kind: "print" | "mill";
  size: [number, number, number];
  levels: { z: number; paths: Record<string, number[][]> }[];
  surface?: { x0: number; y0: number; step: number; columns: number; z: number[] };
}

/** Line segments of each kind, and where each level ends (counted in points) for a draw range. */
export function segments(d: PathsData): Record<string, { at: Float32Array; ends: number[] }> {
  const kinds = [...new Set(d.levels.flatMap((l) => Object.keys(l.paths)))];
  return Object.fromEntries(kinds.map((kind) => {
    const n = d.levels.reduce((s, l) => s + (l.paths[kind] ?? []).reduce((a, p) => a + Math.max(0, p.length / 2 - 1), 0), 0);
    const at = new Float32Array(n * 6), ends: number[] = [];
    let k = 0;
    for (const { z, paths } of d.levels) {
      for (const p of paths[kind] ?? []) for (let i = 0; i + 3 < p.length; i += 2) { at.set([p[i]!, p[i + 1]!, z, p[i + 2]!, p[i + 3]!, z], k); k += 6; }
      ends.push(k / 3);
    }
    return [kind, { at, ends }];
  }));
}
