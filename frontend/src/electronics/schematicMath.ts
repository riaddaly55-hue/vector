/** A circuit as rails and columns: every node is a horizontal line, the highest voltage on top, every part a column between its lines. */
export interface PartRow { name: string; kind: string; nodes: string[]; label: string }
export interface Placed extends PartRow { x: number; /** height of each node's line */ y: number[]; /** middle of the symbol */ at: number; /** the first node lies on top */ down: boolean }
export interface Rail { node: string; y: number; x0: number; x1: number }
export interface Drawing { width: number; height: number; parts: Placed[]; rails: Rail[]; dots: [number, number][] }

const COLUMN = 92, ROW = 92, LEFT = 70, TOP = 34, SIDE = 30;
/** where the leads of a part meet the lines, beside its column */
export function leads(p: { kind: string; x: number }): number[] {
  return p.kind === "U" ? [p.x, p.x + SIDE, p.x - SIDE] : p.kind === "Q" || p.kind === "M" ? [p.x, p.x - SIDE, p.x] : [p.x, p.x];
}

export function drawing(parts: PartRow[], level: Record<string, number>): Drawing {
  const nodes = [...new Set(parts.flatMap((p) => p.nodes))], most = nodes.reduce((m, n) => Math.max(m, Math.abs(level[n] ?? 0)), 0);
  // a signal that swings around zero stands above ground, not a hair below it
  const order = nodes.map((n, i) => ({ n, v: n === "0" || Math.abs(level[n] ?? 0) < 0.01 * most ? 0 : level[n]!, i })).sort((a, b) => b.v - a.v || (a.n === "0" ? 1 : b.n === "0" ? -1 : a.i - b.i)).map((x) => x.n);
  const row = (n: string) => TOP + order.indexOf(n) * ROW;
  const placed = parts.map((p, i): Placed => {
    const x = LEFT + (i + 0.5) * COLUMN, y = p.nodes.map(row);
    // the two ends of the current; an amplifier stands beside its output
    const [a, b] = p.kind === "Q" || p.kind === "M" ? [y[0]!, y[2]!] : p.kind === "U" ? [y[0]!, y[0]! === row(order[order.length - 1]!) ? y[0]! - ROW : y[0]! + ROW] : [y[0]!, y[1]!];
    // the symbol stands in the first gap below the upper line: no line runs through it
    return { ...p, x, y, at: Math.min(a, b) + ROW / 2, down: a <= b };
  });
  const rails: Rail[] = [], dots: [number, number][] = [];
  for (const n of order) {
    const xs = placed.flatMap((p) => leads(p).filter((_, k) => p.nodes[k] === n)).sort((a, b) => a - b);
    rails.push({ node: n, y: row(n), x0: xs[0]!, x1: xs[xs.length - 1]! });
    for (const x of xs.slice(1, -1)) dots.push([x, row(n)]);
  }
  return { width: LEFT + parts.length * COLUMN + 20, height: TOP + (order.length - 1) * ROW + 40, parts: placed, rails, dots };
}

/** Mean voltage of every node, for the order of the lines. */
export function levels(course: { v?: Record<string, number[]>; dc?: Record<string, number> } | undefined, nodes: string[]): Record<string, number> {
  if (course?.dc) return course.dc;
  if (!course?.v) return Object.fromEntries(nodes.map((n, i) => [n, nodes.length - i]));
  return Object.fromEntries(nodes.map((n) => { const x = course.v![n] ?? []; return [n, x.slice(x.length >> 1).reduce((a, b) => a + b, 0) / Math.max(1, x.length - (x.length >> 1))]; }));
}
